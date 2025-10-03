import os
import duckdb
import pandas as pd
from pathlib import Path
from typing import TypedDict, Dict, Any, Optional, List, Tuple
from langgraph.graph import StateGraph, END
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
import logging
import json
from dotenv import load_dotenv
import glob
import traceback

# Load environment variables from .env file
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class MultiDatasetState(TypedDict):
    """State schema for the multi-dataset query processing workflow"""
    user_query: str
    available_datasets: List[Dict[str, Any]]
    selected_datasets: List[str]
    dataset_selection_reasoning: str
    combined_schema: str
    generated_sql: str
    sql_results: Optional[Any]
    sql_error: Optional[str]
    final_answer: str
    needs_join: bool
    join_strategy: Optional[str]
    sql_correction_attempts: int
    corrected_sql: Optional[str]
    # New fields for multiple SQL queries
    sql_queries: List[Dict[str, Any]]  # List of {"query": str, "purpose": str, "results": Any, "error": str}
    current_query_index: int
    needs_more_queries: bool
    all_query_results: List[Dict[str, Any]]

class DatasetInfo:
    """Class to represent information about a single dataset"""
    
    def __init__(self, parquet_path: str, description_path: str):
        self.parquet_path = str(Path(parquet_path).resolve())  # Convert to absolute path
        self.description_path = str(Path(description_path).resolve())  # Convert to absolute path
        self.name = Path(parquet_path).stem
        self.description = ""
        self.schema = []
        self.row_count = 0
        self.sample_data = []
        
    def load_metadata(self) -> bool:
        """Load description and schema information"""
        try:
            # Load description
            if Path(self.description_path).exists():
                with open(self.description_path, 'r', encoding='utf-8') as f:
                    self.description = f.read().strip()
            else:
                logger.warning(f"Description file not found: {self.description_path}")
                self.description = f"Dataset: {self.name} (no description available)"
            
            # Load schema and basic stats
            conn = duckdb.connect()
            try:
                # Get schema
                schema_info = conn.execute(f"DESCRIBE SELECT * FROM '{self.parquet_path}' LIMIT 0").fetchall()
                self.schema = [(col[0], col[1]) for col in schema_info]
                
                # Get row count
                self.row_count = conn.execute(f"SELECT COUNT(*) FROM '{self.parquet_path}'").fetchone()[0]
                
                # Get sample data
                sample_data = conn.execute(f"SELECT * FROM '{self.parquet_path}' LIMIT 3").fetchall()
                columns = [col[0] for col in schema_info]
                self.sample_data = [dict(zip(columns, row)) for row in sample_data]
                
            finally:
                conn.close()
            
            return True
            
        except Exception as e:
            logger.error(f"Error loading metadata for {self.name}: {str(e)}")
            return False
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for easy serialization"""
        return {
            "name": self.name,
            "parquet_path": self.parquet_path,
            "description_path": self.description_path,
            "description": self.description,  # Keep full description
            "schema": self.schema,
            "row_count": self.row_count,
            "sample_data": self.sample_data[:2]  # Limit sample data for context
        }

class MultiDatasetQueryProcessor:
    """LangGraph workflow for processing queries across multiple datasets"""
    
    def __init__(self, 
                 data_folder: str,
                 openai_api_key: Optional[str] = None,
                 llm_model: Optional[str] = None, 
                 temperature: float = 0.1):
        """
        Initialize the Multi-Dataset Query Processor
        
        Args:
            data_folder: Path to folder containing organized subdirectories
            openai_api_key: OpenAI API key for LLM access (will use env var if not provided)
            llm_model: The LLM model to use (will use env var if not provided)
            temperature: Temperature for LLM responses
        """
        # Use environment variables if not provided
        self.openai_api_key = openai_api_key or os.getenv("OPENAI_API_KEY")
        self.llm_model = llm_model or os.getenv("OPENAI_MODEL_NAME") or "gpt-4o-mini"
        
        if not self.openai_api_key:
            raise ValueError("OpenAI API key is required. Set OPENAI_API_KEY in .env file or pass as parameter.")
        
        logger.info(f"Initializing MultiDatasetQueryProcessor with model: {self.llm_model}")
        
        try:
            self.llm = ChatOpenAI(
                api_key=self.openai_api_key,
                model=self.llm_model, 
                temperature=temperature
            )
            logger.info("ChatOpenAI initialized successfully")
        except Exception as e:
            logger.error(f"Error initializing ChatOpenAI: {str(e)}")
            raise
        
        self.data_folder = Path(data_folder)
        self.parquet_files_dir = self.data_folder / "parquet_files"
        self.description_files_dir = self.data_folder / "description_files"
        self.uploaded_files_dir = self.data_folder / "uploaded_files"
        
        # Validate data folder structure exists
        if not self.data_folder.exists():
            raise ValueError(f"Data folder does not exist: {self.data_folder}")
        
        if not self.parquet_files_dir.exists():
            raise ValueError(f"Parquet files directory does not exist: {self.parquet_files_dir}")
            
        # Build the workflow graph
        try:
            self.workflow = self._build_workflow()
            logger.info("Workflow graph built successfully")
        except Exception as e:
            logger.error(f"Error building workflow: {str(e)}")
            raise
    
    def _build_workflow(self) -> StateGraph:
        """Build and return the LangGraph workflow"""
        workflow = StateGraph(MultiDatasetState)
        
        # Add nodes
        workflow.add_node("discover_datasets", self._discover_datasets_node)
        workflow.add_node("select_datasets", self._select_datasets_node)
        workflow.add_node("plan_sql_queries", self._plan_sql_queries_node)
        workflow.add_node("execute_sql", self._execute_sql_node)
        workflow.add_node("correct_sql", self._correct_sql_node)
        workflow.add_node("decide_next_query", self._decide_next_query_node)
        workflow.add_node("generate_answer", self._generate_answer_node)
        
        # Define the flow
        workflow.set_entry_point("discover_datasets")
        workflow.add_edge("discover_datasets", "select_datasets")
        workflow.add_edge("select_datasets", "plan_sql_queries")
        workflow.add_edge("plan_sql_queries", "execute_sql")
        
        # Conditional edge: if SQL fails, try correction; otherwise decide next step
        workflow.add_conditional_edges(
            "execute_sql",
            self._should_correct_sql,
            {
                "correct": "correct_sql",
                "continue": "decide_next_query"
            }
        )
        workflow.add_edge("correct_sql", "execute_sql")  # Try execution again after correction
        
        # Conditional edge: check if more queries needed or go to final answer
        workflow.add_conditional_edges(
            "decide_next_query",
            self._should_run_more_queries,
            {
                "more_queries": "execute_sql",
                "generate_answer": "generate_answer"
            }
        )
        workflow.add_edge("generate_answer", END)
        
        return workflow.compile()
    
    def _discover_datasets_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node 1: Discover Datasets
        Scans the organized folder structure and loads metadata for all available datasets
        """
        logger.info(f"Discovering datasets in {self.parquet_files_dir}...")
        
        available_datasets = []
        
        try:
            # Find all parquet files in parquet_files subdirectory
            parquet_files = list(self.parquet_files_dir.glob("*.parquet"))
            
            if not parquet_files:
                raise FileNotFoundError(f"No parquet files found in {self.parquet_files_dir}")
            
            logger.info(f"Found {len(parquet_files)} parquet file(s)")
            
            for parquet_file in parquet_files:
                # Look for corresponding description file in description_files directory
                description_file_name = f"{parquet_file.stem}_description.txt"
                description_file = self.description_files_dir / description_file_name
                
                # If the standard pattern doesn't exist, try without the _description suffix
                if not description_file.exists():
                    alt_description_name = f"{parquet_file.stem}.txt"
                    alt_description_file = self.description_files_dir / alt_description_name
                    if alt_description_file.exists():
                        description_file = alt_description_file
                
                # Create dataset info object with full paths
                dataset_info = DatasetInfo(str(parquet_file), str(description_file))
                
                if dataset_info.load_metadata():
                    available_datasets.append(dataset_info.to_dict())
                    logger.info(f"Loaded dataset: {dataset_info.name} ({dataset_info.row_count} rows)")
                else:
                    logger.warning(f"Failed to load dataset: {dataset_info.name}")
            
            if not available_datasets:
                raise RuntimeError("No datasets could be loaded successfully")
            
            logger.info(f"Discovered {len(available_datasets)} dataset(s)")
            return {
                **state,
                "available_datasets": available_datasets
            }
            
        except Exception as e:
            logger.error(f"Error discovering datasets: {str(e)}")
            return {
                **state,
                "available_datasets": []
            }
    
    def _select_datasets_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node 2: Select Datasets
        Uses LLM to intelligently select which datasets are needed for the query
        """
        logger.info("Selecting relevant datasets...")
        
        # Prepare dataset summaries for the LLM
        dataset_summaries = []
        for dataset in state['available_datasets']:
            # Extract sheet information from dataset name if it exists
            dataset_name = dataset['name']
            sheet_info = ""
            if '_' in dataset_name and not dataset_name.endswith('.csv'):
                # Likely a sheet from Excel file
                parts = dataset_name.split('_')
                if len(parts) >= 2:
                    sheet_info = f" [Sheet: {parts[-1]}]"
            
            # FIXED: Use full description instead of truncated version
            summary = f"""
DATASET: {dataset_name}{sheet_info}
DESCRIPTION: {dataset['description']}
COLUMNS: {', '.join([f"{col[0]} ({col[1]})" for col in dataset['schema']])}
ROWS: {dataset['row_count']}
SAMPLE: {dataset['sample_data'][0] if dataset['sample_data'] else 'No sample data'}
"""
            dataset_summaries.append(summary)
        
        datasets_context = "\n" + "="*50 + "\n".join(dataset_summaries)
        
        prompt = f"""
You are a data analyst. Analyze the user query and available datasets to determine which datasets are needed.

NOTE: Some datasets may be from different sheets of the same Excel file (indicated by [Sheet: name]).

USER QUERY: {state['user_query']}

AVAILABLE DATASETS:
{datasets_context}

TASK:
1. Determine which datasets are relevant to answer the user's query
2. Consider if datasets from different Excel sheets need to be combined/joined
3. Decide if multiple datasets need to be combined/joined
4. Provide reasoning for your selections

RESPONSE FORMAT (JSON):
{{
    "selected_datasets": ["dataset1", "dataset2", ...],
    "needs_join": true/false,
    "join_strategy": "explanation of how to join if needed",
    "reasoning": "detailed explanation of why these datasets were selected and how they relate"
}}

Return ONLY the JSON response, no additional text.
"""
        
        try:
            messages = [SystemMessage(content=prompt)]
            response = self.llm.invoke(messages)
            response_text = response.content.strip()
            
            # Clean up JSON response
            if response_text.startswith('```json'):
                response_text = response_text[7:-3]
            elif response_text.startswith('```'):
                response_text = response_text[3:-3]
            
            selection_result = json.loads(response_text)
            
            selected_datasets = selection_result.get("selected_datasets", [])
            needs_join = selection_result.get("needs_join", False)
            join_strategy = selection_result.get("join_strategy", "")
            reasoning = selection_result.get("reasoning", "No reasoning provided")
            
            # Validate selected datasets exist
            available_names = [ds["name"] for ds in state['available_datasets']]
            valid_selections = [ds for ds in selected_datasets if ds in available_names]
            
            if not valid_selections:
                # Fallback: select all datasets (limit to 3 for performance)
                valid_selections = available_names[:3]
                reasoning += " (Fallback: Selected first 3 datasets due to selection error)"
            
            logger.info(f"Selected datasets: {valid_selections}")
            logger.info(f"Reasoning: {reasoning}")
            
            return {
                **state,
                "selected_datasets": valid_selections,
                "needs_join": needs_join,
                "join_strategy": join_strategy,
                "dataset_selection_reasoning": reasoning
            }
            
        except Exception as e:
            logger.error(f"Error selecting datasets: {str(e)}")
            # Fallback: use first dataset
            fallback_dataset = [state['available_datasets'][0]["name"]] if state['available_datasets'] else []
            return {
                **state,
                "selected_datasets": fallback_dataset,
                "needs_join": False,
                "join_strategy": "",
                "dataset_selection_reasoning": f"Error in selection, using fallback: {str(e)}"
            }
    
    def _plan_sql_queries_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node 3: Plan SQL Queries
        Plans multiple SQL queries that might be needed to fully answer the user's question
        """
        logger.info("Planning SQL queries...")
        
        # Get schema information for selected datasets
        selected_dataset_info = []
        for dataset in state['available_datasets']:
            if dataset['name'] in state['selected_datasets']:
                selected_dataset_info.append(dataset)
        
        # Build schema context
        schema_parts = []
        for dataset in selected_dataset_info:
            # Identify if this is from an Excel sheet
            dataset_name = dataset['name']
            sheet_info = ""
            if '_' in dataset_name and not dataset_name.endswith('.csv'):
                parts = dataset_name.split('_')
                if len(parts) >= 2:
                    sheet_info = f" [Excel Sheet: {parts[-1]}]"
            
            schema_info = f"""
TABLE: '{dataset['parquet_path']}' (alias: {dataset['name']})
SOURCE: {dataset_name}{sheet_info}
COLUMNS: {', '.join([f"{col[0]} ({col[1]})" for col in dataset['schema']])}
DESCRIPTION: {dataset['description']}
SAMPLE DATA: {dataset['sample_data'][0] if dataset['sample_data'] else 'No sample'}
"""
            schema_parts.append(schema_info)
        
        combined_schema = "\n" + "="*40 + "\n".join(schema_parts)
        
        # Determine if we need joins
        if state['needs_join'] and len(selected_dataset_info) > 1:
            join_guidance = f"""
MULTI-TABLE ANALYSIS AVAILABLE:
- Tables available: {[ds['name'] for ds in selected_dataset_info]}
- Join strategy: {state['join_strategy']}
- You can create multiple queries to analyze data step by step
- Consider exploratory queries first, then focused analysis
- Note: Some datasets may be from different sheets of the same Excel file
"""
        else:
            join_guidance = f"""
SINGLE TABLE ANALYSIS:
- Primary table: '{selected_dataset_info[0]['parquet_path'] if selected_dataset_info else 'ERROR'}'
- You can create multiple queries for comprehensive analysis
"""
        
        prompt = f"""
You are an expert SQL analyst. Plan multiple SQL queries to comprehensively answer the user's question.

USER QUERY: {state['user_query']}

DATASET SELECTION REASONING: {state['dataset_selection_reasoning']}

{join_guidance}

AVAILABLE SCHEMAS:
{combined_schema}

INSTRUCTIONS:
- Break down the analysis into multiple logical SQL queries if beneficial
- Start with exploratory queries (e.g., data overview, counts, distributions)
- Then create focused queries to answer specific aspects
- Each query should build understanding towards the final answer
- Use full file paths in FROM clauses
- ALWAYS enclose ALL column names in double quotes
- Maximum 4 queries for performance

RESPONSE FORMAT (JSON):
{{
    "queries": [
        {{
            "query": "SELECT ...",
            "purpose": "Brief description of what this query does"
        }},
        {{
            "query": "SELECT ...",
            "purpose": "Brief description of what this query does"
        }}
    ],
    "reasoning": "Explanation of the multi-query strategy"
}}

Return ONLY the JSON response, no additional text.
"""
        
        try:
            messages = [SystemMessage(content=prompt)]
            response = self.llm.invoke(messages)
            response_text = response.content.strip()
            
            # Clean up JSON response
            if response_text.startswith('```json'):
                response_text = response_text[7:-3]
            elif response_text.startswith('```'):
                response_text = response_text[3:-3]
            
            query_plan = json.loads(response_text)
            
            sql_queries = []
            for i, query_info in enumerate(query_plan.get("queries", [])):
                sql_query = query_info.get("query", "").strip()
                
                # Clean up the SQL
                if sql_query.startswith('```sql'):
                    sql_query = sql_query[6:]
                if sql_query.startswith('```'):
                    sql_query = sql_query[3:]
                if sql_query.endswith('```'):
                    sql_query = sql_query[:-3]
                sql_query = sql_query.strip()
                
                sql_queries.append({
                    "query": sql_query,
                    "purpose": query_info.get("purpose", f"Query {i+1}"),
                    "results": None,
                    "error": None
                })
            
            # Fallback to single query if planning failed
            if not sql_queries:
                fallback_query = f'SELECT * FROM \'{selected_dataset_info[0]["parquet_path"]}\' LIMIT 10'
                sql_queries = [{
                    "query": fallback_query,
                    "purpose": "Fallback data exploration",
                    "results": None,
                    "error": None
                }]
            
            # Set first query as current
            current_sql = sql_queries[0]["query"] if sql_queries else ""
            
            logger.info(f"Planned {len(sql_queries)} SQL queries")
            
            return {
                **state,
                "sql_queries": sql_queries,
                "current_query_index": 0,
                "generated_sql": current_sql,
                "combined_schema": combined_schema,
                "all_query_results": [],
                "needs_more_queries": len(sql_queries) > 1
            }
            
        except Exception as e:
            logger.error(f"Error planning SQL queries: {str(e)}")
            # Fallback to single query
            fallback_query = f'SELECT * FROM \'{selected_dataset_info[0]["parquet_path"]}\' LIMIT 10' if selected_dataset_info else "-- Error: No datasets available"
            return {
                **state,
                "sql_queries": [{
                    "query": fallback_query,
                    "purpose": f"Fallback query due to planning error: {str(e)}",
                    "results": None,
                    "error": None
                }],
                "current_query_index": 0,
                "generated_sql": fallback_query,
                "combined_schema": combined_schema,
                "all_query_results": [],
                "needs_more_queries": False
            }
    
    def _execute_sql_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node 4: Execute SQL
        Executes the current SQL query and stores results
        """
        current_index = state.get('current_query_index', 0)
        sql_queries = state.get('sql_queries', [])
        
        if current_index >= len(sql_queries):
            logger.error("Current query index out of range")
            return {
                **state,
                "sql_error": "Current query index out of range"
            }
        
        current_query_info = sql_queries[current_index]
        current_sql = current_query_info["query"]
        
        logger.info(f"Executing SQL query {current_index + 1}/{len(sql_queries)}")
        logger.info(f"Purpose: {current_query_info['purpose']}")
        logger.info(f"SQL: {current_sql}")
        
        conn = duckdb.connect()
        try:
            # Execute the SQL query
            result = conn.execute(current_sql).fetchall()
            columns = [desc[0] for desc in conn.description]
            
            # Convert to DataFrame for better formatting
            if result:
                df = pd.DataFrame(result, columns=columns)
                sql_results = df.to_dict('records')
            else:
                sql_results = []
            
            logger.info(f"SQL executed successfully. Returned {len(sql_results)} rows")
            
            # Update the current query with results
            updated_queries = sql_queries.copy()
            updated_queries[current_index] = {
                **current_query_info,
                "results": sql_results,
                "error": None
            }
            
            # Add to all results for final answer
            all_results = state.get('all_query_results', []).copy()
            all_results.append({
                "query_index": current_index + 1,
                "purpose": current_query_info['purpose'],
                "sql": current_sql,
                "results": sql_results,
                "error": None
            })
            
            return {
                **state,
                "sql_queries": updated_queries,
                "sql_results": sql_results,
                "sql_error": None,
                "generated_sql": current_sql,  # Keep current SQL for potential correction
                "all_query_results": all_results
            }
            
        except Exception as e:
            error_msg = str(e)
            logger.error(f"SQL execution error: {error_msg}")
            
            # Update the current query with error
            updated_queries = sql_queries.copy()
            updated_queries[current_index] = {
                **current_query_info,
                "results": None,
                "error": error_msg
            }
            
            # Provide helpful error context
            error_context = f"""
ERROR: {error_msg}
QUERY PURPOSE: {current_query_info['purpose']}
SELECTED DATASETS: {state['selected_datasets']}
NEEDS JOIN: {state['needs_join']}
SCHEMA INFO: {state.get('combined_schema', 'Schema not available')}
"""
            
            return {
                **state,
                "sql_queries": updated_queries,
                "sql_results": None,
                "sql_error": error_context,
                "generated_sql": current_sql
            }
        finally:
            conn.close()
    
    def _should_correct_sql(self, state: MultiDatasetState) -> str:
        """Decide whether to attempt SQL correction or continue to next step"""
        # Only attempt correction if there's an error and we haven't tried too many times
        if (state.get('sql_error') and 
            state.get('sql_correction_attempts', 0) < 2 and
            state.get('sql_results') is None):
            return "correct"
        else:
            return "continue"
    
    def _should_run_more_queries(self, state: MultiDatasetState) -> str:
        """Decide whether to run more queries or generate final answer"""
        needs_more_queries = state.get('needs_more_queries', False)
        
        if needs_more_queries:
            return "more_queries"
        else:
            return "generate_answer"
    
    def _decide_next_query_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node: Decide Next Query
        Moves to the next planned query or determines if more queries are needed
        """
        current_index = state.get('current_query_index', 0)
        sql_queries = state.get('sql_queries', [])
        
        logger.info(f"Completed query {current_index + 1}/{len(sql_queries)}")
        
        # Check if there are more queries to run
        next_index = current_index + 1
        
        if next_index < len(sql_queries):
            next_query = sql_queries[next_index]["query"]
            logger.info(f"Moving to query {next_index + 1}/{len(sql_queries)}")
            
            return {
                **state,
                "current_query_index": next_index,
                "generated_sql": next_query,
                "sql_correction_attempts": 0,  # Reset correction attempts for new query
                "sql_error": None,  # Clear any previous errors
                "needs_more_queries": True
            }
        else:
            logger.info("All planned queries completed")
            return {
                **state,
                "needs_more_queries": False
            }
    
    def _correct_sql_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node: Correct SQL
        Attempts to fix SQL errors using LLM analysis of the error and schema
        """
        logger.info("Attempting SQL correction...")
        
        # Get detailed schema information for correction
        selected_dataset_info = []
        for dataset in state['available_datasets']:
            if dataset['name'] in state['selected_datasets']:
                selected_dataset_info.append(dataset)
        
        # Build detailed schema with exact column names
        schema_details = []
        for dataset in selected_dataset_info:
            # Add sheet information if available
            dataset_name = dataset['name']
            sheet_info = ""
            if '_' in dataset_name and not dataset_name.endswith('.csv'):
                parts = dataset_name.split('_')
                if len(parts) >= 2:
                    sheet_info = f" [Excel Sheet: {parts[-1]}]"
            
            # FIXED: Include full description in correction context
            schema_info = f"""
TABLE: '{dataset['parquet_path']}' (alias: {dataset_name})
SOURCE: {dataset_name}{sheet_info}
FULL DESCRIPTION: {dataset['description']}
EXACT COLUMN NAMES (use these exactly, with quotes if they contain spaces):
{chr(10).join([f'  "{col[0]}" ({col[1]})' for col in dataset['schema']])}

SAMPLE DATA FOR REFERENCE:
{dataset['sample_data'][0] if dataset['sample_data'] else 'No sample data'}
"""
            schema_details.append(schema_info)
        
        detailed_schema = "\n" + "="*50 + "\n".join(schema_details)
        
        correction_prompt = f"""
You are an expert SQL debugger. Fix the SQL query based on the error message and correct schema.

ORIGINAL USER QUERY: {state['user_query']}

FAILED SQL QUERY:
{state['generated_sql']}

ERROR MESSAGE:
{state['sql_error']}

CORRECT SCHEMA INFORMATION:
{detailed_schema}

COMMON ISSUES TO FIX:
1. Column names with spaces must be enclosed in double quotes (e.g., "Ground Truth")
2. Check exact spelling and capitalization of column names
3. Ensure table paths are correct (should include parquet_files subdirectory)
4. Fix any syntax errors
5. Be aware that datasets may come from different Excel sheets

INSTRUCTIONS:
- Use the EXACT column names from the schema above
- Enclose column names with spaces or special characters in double quotes
- Keep the same logic and intent as the original query
- Only fix the technical errors, don't change the query purpose
- Ensure file paths include the correct subdirectory structure
- Review the full dataset descriptions to understand the data context

Return ONLY the corrected SQL query, no explanations.
"""
        
        try:
            messages = [SystemMessage(content=correction_prompt)]
            response = self.llm.invoke(messages)
            corrected_sql = response.content.strip()
            
            # Clean up the SQL
            if corrected_sql.startswith('```sql'):
                corrected_sql = corrected_sql[6:]
            if corrected_sql.startswith('```'):
                corrected_sql = corrected_sql[3:]
            if corrected_sql.endswith('```'):
                corrected_sql = corrected_sql[:-3]
            
            corrected_sql = corrected_sql.strip()
            
            attempts = state.get('sql_correction_attempts', 0) + 1
            
            logger.info(f"SQL correction attempt #{attempts} completed")
            logger.info(f"Corrected SQL: {corrected_sql}")
            
            # Update the current query in the sql_queries list with the corrected SQL
            current_index = state.get('current_query_index', 0)
            sql_queries = state.get('sql_queries', []).copy()
            if current_index < len(sql_queries):
                sql_queries[current_index] = {
                    **sql_queries[current_index],
                    "query": corrected_sql
                }
            
            return {
                **state,
                "sql_queries": sql_queries,  # Update the queries list with corrected SQL
                "generated_sql": corrected_sql,  # Replace the failed SQL with corrected version
                "corrected_sql": corrected_sql,
                "sql_correction_attempts": attempts,
                "sql_error": None  # Clear the error to allow retry
            }
            
        except Exception as e:
            logger.error(f"Error in SQL correction: {str(e)}")
            attempts = state.get('sql_correction_attempts', 0) + 1
            
            return {
                **state,
                "sql_correction_attempts": attempts,
                "sql_error": f"Correction failed: {str(e)}\nOriginal error: {state.get('sql_error', 'Unknown error')}"
            }
    
    def _generate_answer_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node 5: Generate Answer
        Creates comprehensive answer based on results from potentially multiple datasets
        """
        logger.info("Generating final answer...")
        
        # FIXED: Get full dataset descriptions for answer generation
        selected_dataset_descriptions = []
        for dataset in state['available_datasets']:
            if dataset['name'] in state['selected_datasets']:
                dataset_name = dataset['name']
                sheet_info = ""
                if '_' in dataset_name and not dataset_name.endswith('.csv'):
                    parts = dataset_name.split('_')
                    if len(parts) >= 2:
                        sheet_info = f" [Excel Sheet: {parts[-1]}]"
                
                desc_info = f"""
DATASET: {dataset_name}{sheet_info}
FULL DESCRIPTION: {dataset['description']}
SCHEMA: {', '.join([f"{col[0]} ({col[1]})" for col in dataset['schema']])}
"""
                selected_dataset_descriptions.append(desc_info)
        
        dataset_context = "\n" + "="*40 + "\n".join(selected_dataset_descriptions)
        
        # Prepare context
        context_parts = [
            f"USER QUERY: {state['user_query']}",
            f"\nDATASET INFORMATION:",
            dataset_context,
            f"\nDATASET SELECTION:",
            f"- Selected: {', '.join(state['selected_datasets'])}",
            f"- Reasoning: {state['dataset_selection_reasoning']}",
            f"- Multi-dataset join: {state['needs_join']}"
        ]
        
        context_parts.append(f"\nGENERATED SQL:\n{state['generated_sql']}")
        
        # Add correction info if SQL was corrected
        if state.get('sql_correction_attempts', 0) > 0:
            context_parts.append(f"\nSQL CORRECTIONS: {state['sql_correction_attempts']} attempt(s) made")
            if state.get('corrected_sql'):
                context_parts.append(f"FINAL SQL: {state['corrected_sql']}")
        
        if state.get('sql_error'):
            context_parts.append(f"\nSQL EXECUTION ERROR:\n{state['sql_error']}")
            context_parts.append("\nPlease explain what went wrong and suggest how the query could be fixed.")
        elif state.get('sql_results') is not None:
            results = state['sql_results']
            if len(results) > 0:
                # Format results nicely
                if len(results) <= 15:
                    results_str = pd.DataFrame(results).to_string(index=False)
                else:
                    # Show sample for large results
                    sample_results = results[:10]
                    results_str = pd.DataFrame(sample_results).to_string(index=False)
                    results_str += f"\n... (showing 10 of {len(results)} total rows)"
                
                context_parts.append(f"\nQUERY RESULTS:\n{results_str}")
            else:
                context_parts.append("\nQUERY RESULTS: No data returned")
        
        full_context = "\n".join(context_parts)
        
        prompt = f"""
You are a data analyst. Answer the user's query based on the comprehensive multi-dataset analysis results.

USER QUERY: {state['user_query']}

DATASET INFORMATION:
{dataset_context}

DATASET SELECTION:
- Selected: {', '.join(state['selected_datasets'])}
- Reasoning: {state['dataset_selection_reasoning']}
- Multi-dataset join: {state['needs_join']}

ALL EXECUTED QUERIES AND RESULTS:
"""
        
        # Add all query results to the prompt
        for i, query_result in enumerate(state.get('all_query_results', [])):
            prompt += f"""
QUERY {query_result['query_index']}:
Purpose: {query_result['purpose']}
SQL: {query_result['sql']}
"""
            if query_result.get('error'):
                prompt += f"Error: {query_result['error']}\n"
            elif query_result.get('results') is not None:
                results = query_result['results']
                if len(results) > 0:
                    if len(results) <= 10:
                        results_str = pd.DataFrame(results).to_string(index=False)
                    else:
                        sample_results = results[:5]
                        results_str = pd.DataFrame(sample_results).to_string(index=False)
                        results_str += f"\n... (showing 5 of {len(results)} total rows)"
                    prompt += f"Results:\n{results_str}\n"
                else:
                    prompt += "Results: No data returned\n"
            prompt += "="*50 + "\n"
        
        # Add correction info if any SQL was corrected
        if state.get('sql_correction_attempts', 0) > 0:
            prompt += f"\nSQL CORRECTIONS MADE: {state['sql_correction_attempts']} attempt(s)\n"
        
        prompt += f"""

Provide a comprehensive answer that:
1. Directly answers the user's question using insights from ALL executed queries
2. Explains which datasets were used and why (reference the full descriptions when relevant)
3. If Excel sheets were used, mention which specific sheets provided the data
4. Synthesizes findings from multiple queries to provide complete insights
5. Highlights any patterns, trends, or relationships discovered across queries
6. Mentions any SQL corrections that were made (if applicable)
7. Mentions any limitations or caveats
8. Uses the dataset descriptions to provide context about the data sources

Keep the response clear and actionable. Reference specific query results when making claims, and explain how the multiple queries worked together to answer the question comprehensively.
"""
        
        try:
            messages = [SystemMessage(content=prompt)]
            response = self.llm.invoke(messages)
            final_answer = response.content.strip()
            
            logger.info("Final answer generated successfully")
            return {**state, "final_answer": final_answer}
            
        except Exception as e:
            logger.error(f"Error generating final answer: {str(e)}")
            return {
                **state, 
                "final_answer": f"Error generating response: {str(e)}\n\nRaw results: {state.get('sql_results', 'No results')}"
            }
    
    def process_query(self, user_query: str) -> str:
        """
        Process a user query through the complete multi-dataset workflow
        
        Args:
            user_query: The user's question
            
        Returns:
            Final answer string
        """
        logger.info(f"Starting multi-dataset query processing for: '{user_query[:50]}...'")
        
        # Initialize state
        initial_state = MultiDatasetState(
            user_query=user_query,
            available_datasets=[],
            selected_datasets=[],
            dataset_selection_reasoning="",
            combined_schema="",
            generated_sql="",
            sql_results=None,
            sql_error=None,
            final_answer="",
            needs_join=False,
            join_strategy=None,
            sql_correction_attempts=0,
            corrected_sql=None,
            # Initialize new fields for multiple queries
            sql_queries=[],
            current_query_index=0,
            needs_more_queries=False,
            all_query_results=[]
        )
        
        # Run the workflow
        final_state = self.workflow.invoke(initial_state)
        
        logger.info("Multi-dataset query processing completed")
        return final_state["final_answer"]