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

class DatasetInfo:
    """Class to represent information about a single dataset"""
    
    def __init__(self, parquet_path: str, description_path: str):
        self.parquet_path = parquet_path
        self.description_path = description_path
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
            "description": self.description,
            "schema": self.schema,
            "row_count": self.row_count,
            "sample_data": self.sample_data[:2]  # Limit sample data for context
        }

class MultiDatasetQueryProcessor:
    """LangGraph workflow for processing queries across multiple datasets"""
    
    def __init__(self, 
                 data_folder: str,
                 openai_api_key: str, 
                 llm_model: str = "gpt-4o-mini", 
                 temperature: float = 0.1):
        """
        Initialize the Multi-Dataset Query Processor
        
        Args:
            data_folder: Path to folder containing parquet files and descriptions
            openai_api_key: OpenAI API key for LLM access
            llm_model: The LLM model to use
            temperature: Temperature for LLM responses
        """
        self.llm = ChatOpenAI(
            api_key=openai_api_key,
            model=llm_model, 
            temperature=temperature
        )
        self.data_folder = Path(data_folder)
        
        # Build the workflow graph
        self.workflow = self._build_workflow()
    
    def _build_workflow(self) -> StateGraph:
        """Build and return the LangGraph workflow"""
        workflow = StateGraph(MultiDatasetState)
        
        # Add nodes
        workflow.add_node("discover_datasets", self._discover_datasets_node)
        workflow.add_node("select_datasets", self._select_datasets_node)
        workflow.add_node("generate_sql", self._generate_sql_node)
        workflow.add_node("execute_sql", self._execute_sql_node)
        workflow.add_node("correct_sql", self._correct_sql_node)
        workflow.add_node("generate_answer", self._generate_answer_node)
        
        # Define the flow
        workflow.set_entry_point("discover_datasets")
        workflow.add_edge("discover_datasets", "select_datasets")
        workflow.add_edge("select_datasets", "generate_sql")
        workflow.add_edge("generate_sql", "execute_sql")
        
        # Conditional edge: if SQL fails, try correction; otherwise go to answer
        workflow.add_conditional_edges(
            "execute_sql",
            self._should_correct_sql,
            {
                "correct": "correct_sql",
                "continue": "generate_answer"
            }
        )
        workflow.add_edge("correct_sql", "execute_sql")  # Try execution again after correction
        workflow.add_edge("generate_answer", END)
        
        return workflow.compile()
    
    def _discover_datasets_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node 1: Discover Datasets
        Scans the data folder and loads metadata for all available datasets
        """
        logger.info(f"🔍 Discovering datasets in {self.data_folder}...")
        
        available_datasets = []
        
        try:
            # Find all parquet files
            parquet_files = list(self.data_folder.glob("*.parquet"))
            
            if not parquet_files:
                raise FileNotFoundError(f"No parquet files found in {self.data_folder}")
            
            logger.info(f"Found {len(parquet_files)} parquet file(s)")
            
            for parquet_file in parquet_files:
                # Look for corresponding description file
                description_patterns = [
                    parquet_file.with_suffix('.txt'),  # same name with .txt
                    parquet_file.parent / f"{parquet_file.stem}_description.txt",
                    parquet_file.parent / f"{parquet_file.stem} description.txt",
                    parquet_file.parent / f"{parquet_file.stem}_desc.txt"
                ]
                
                description_file = None
                for pattern in description_patterns:
                    if pattern.exists():
                        description_file = pattern
                        break
                
                if not description_file:
                    # Create a minimal description file path (will be handled gracefully)
                    description_file = parquet_file.with_suffix('.txt')
                    logger.warning(f"No description file found for {parquet_file.name}")
                
                # Create dataset info object
                dataset_info = DatasetInfo(str(parquet_file), str(description_file))
                
                if dataset_info.load_metadata():
                    available_datasets.append(dataset_info.to_dict())
                    logger.info(f"✅ Loaded dataset: {dataset_info.name} ({dataset_info.row_count} rows)")
                else:
                    logger.warning(f"⚠️ Failed to load dataset: {dataset_info.name}")
            
            if not available_datasets:
                raise RuntimeError("No datasets could be loaded successfully")
            
            logger.info(f"✅ Discovered {len(available_datasets)} dataset(s)")
            return {
                **state,
                "available_datasets": available_datasets
            }
            
        except Exception as e:
            logger.error(f"❌ Error discovering datasets: {str(e)}")
            return {
                **state,
                "available_datasets": []
            }
    
    def _select_datasets_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node 2: Select Datasets
        Uses LLM to intelligently select which datasets are needed for the query
        """
        logger.info("🎯 Selecting relevant datasets...")
        
        # Prepare dataset summaries for the LLM
        dataset_summaries = []
        for dataset in state['available_datasets']:
            summary = f"""
DATASET: {dataset['name']}
DESCRIPTION: {dataset['description'][:500]}...
COLUMNS: {', '.join([f"{col[0]} ({col[1]})" for col in dataset['schema']])}
ROWS: {dataset['row_count']}
SAMPLE: {dataset['sample_data'][0] if dataset['sample_data'] else 'No sample data'}
"""
            dataset_summaries.append(summary)
        
        datasets_context = "\n" + "="*50 + "\n".join(dataset_summaries)
        
        prompt = f"""
You are a data analyst. Analyze the user query and available datasets to determine which datasets are needed.

USER QUERY: {state['user_query']}

AVAILABLE DATASETS:
{datasets_context}

TASK:
1. Determine which datasets are relevant to answer the user's query
2. Decide if multiple datasets need to be combined/joined
3. Provide reasoning for your selections

RESPONSE FORMAT (JSON):
{{
    "selected_datasets": ["dataset1", "dataset2", ...],
    "needs_join": true/false,
    "join_strategy": "explanation of how to join if needed",
    "reasoning": "detailed explanation of why these datasets were selected"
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
                # Fallback: select all datasets
                valid_selections = available_names[:3]  # Limit to 3 for performance
                reasoning += " (Fallback: Selected first 3 datasets due to selection error)"
            
            logger.info(f"✅ Selected datasets: {valid_selections}")
            logger.info(f"📝 Reasoning: {reasoning}")
            
            return {
                **state,
                "selected_datasets": valid_selections,
                "needs_join": needs_join,
                "join_strategy": join_strategy,
                "dataset_selection_reasoning": reasoning
            }
            
        except Exception as e:
            logger.error(f"❌ Error selecting datasets: {str(e)}")
            # Fallback: use first dataset
            fallback_dataset = [state['available_datasets'][0]["name"]] if state['available_datasets'] else []
            return {
                **state,
                "selected_datasets": fallback_dataset,
                "needs_join": False,
                "join_strategy": "",
                "dataset_selection_reasoning": f"Error in selection, using fallback: {str(e)}"
            }
    
    def _generate_sql_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node 3: Generate SQL
        Creates SQL query that can work with single or multiple datasets
        """
        logger.info("🔧 Generating SQL query...")
        
        # Get schema information for selected datasets
        selected_dataset_info = []
        for dataset in state['available_datasets']:
            if dataset['name'] in state['selected_datasets']:
                selected_dataset_info.append(dataset)
        
        # Build schema context
        schema_parts = []
        for dataset in selected_dataset_info:
            schema_info = f"""
TABLE: '{dataset['parquet_path']}' (alias: {dataset['name']})
COLUMNS: {', '.join([f"{col[0]} ({col[1]})" for col in dataset['schema']])}
DESCRIPTION: {dataset['description'][:300]}...
SAMPLE DATA: {dataset['sample_data'][0] if dataset['sample_data'] else 'No sample'}
"""
            schema_parts.append(schema_info)
        
        combined_schema = "\n" + "="*40 + "\n".join(schema_parts)
        
        # Determine if we need joins
        if state['needs_join'] and len(selected_dataset_info) > 1:
            join_guidance = f"""
MULTI-TABLE QUERY REQUIRED:
- Tables to join: {[ds['name'] for ds in selected_dataset_info]}
- Join strategy: {state['join_strategy']}
- Use full file paths in FROM clauses
- Use table aliases for clarity
- Consider UNION if data should be combined rather than joined
"""
        else:
            join_guidance = f"""
SINGLE TABLE QUERY:
- Use table: '{selected_dataset_info[0]['parquet_path'] if selected_dataset_info else 'ERROR'}'
"""
        
        prompt = f"""
You are an expert SQL analyst. Generate a DuckDB SQL query to answer the user's question.

USER QUERY: {state['user_query']}

DATASET SELECTION REASONING: {state['dataset_selection_reasoning']}

{join_guidance}

AVAILABLE SCHEMAS:
{combined_schema}

IMPORTANT NOTES:
- Use full file paths in FROM clauses (e.g., 'path/to/file.parquet')
- ALWAYS enclose ALL column names in double quotes (e.g., "Column Name", "Query", "Ground Truth")
- For joins, use meaningful table aliases
- For text searches, use LIKE with wildcards and case-insensitive matching
- Consider using UNION if combining similar data from multiple tables
- Use proper aggregation functions when needed
- Ensure column references are properly qualified for multi-table queries

Generate a DuckDB SQL query. Return ONLY the SQL query, no explanations.
"""
        
        try:
            messages = [SystemMessage(content=prompt)]
            response = self.llm.invoke(messages)
            generated_sql = response.content.strip()
            
            # Clean up the SQL
            if generated_sql.startswith('```sql'):
                generated_sql = generated_sql[6:]
            if generated_sql.startswith('```'):
                generated_sql = generated_sql[3:]
            if generated_sql.endswith('```'):
                generated_sql = generated_sql[:-3]
            
            generated_sql = generated_sql.strip()
            
            logger.info("✅ SQL query generated successfully")
            return {
                **state, 
                "generated_sql": generated_sql,
                "combined_schema": combined_schema
            }
            
        except Exception as e:
            logger.error(f"❌ Error generating SQL: {str(e)}")
            return {
                **state, 
                "generated_sql": f"-- Error generating SQL: {str(e)}",
                "combined_schema": combined_schema
            }
    
    def _execute_sql_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node 4: Execute SQL
        Executes the generated SQL against the selected datasets
        """
        logger.info("⚡ Executing SQL query...")
        logger.info(f"📝 Generated SQL: {state['generated_sql']}")
        
        conn = duckdb.connect()
        try:
            # Execute the SQL query
            result = conn.execute(state['generated_sql']).fetchall()
            columns = [desc[0] for desc in conn.description]
            
            # Convert to DataFrame for better formatting
            if result:
                df = pd.DataFrame(result, columns=columns)
                sql_results = df.to_dict('records')
            else:
                sql_results = []
            
            logger.info(f"✅ SQL executed successfully. Returned {len(sql_results)} rows")
            
            return {
                **state,
                "sql_results": sql_results,
                "sql_error": None
            }
            
        except Exception as e:
            error_msg = str(e)
            logger.error(f"❌ SQL execution error: {error_msg}")
            
            # Provide helpful error context
            error_context = f"""
ERROR: {error_msg}

SELECTED DATASETS: {state['selected_datasets']}
NEEDS JOIN: {state['needs_join']}
SCHEMA INFO: {state.get('combined_schema', 'Schema not available')}
"""
            
            return {
                **state,
                "sql_results": None,
                "sql_error": error_context
            }
        finally:
            conn.close()
    
    def _should_correct_sql(self, state: MultiDatasetState) -> str:
        """Decide whether to attempt SQL correction or continue to answer generation"""
        # Only attempt correction if there's an error and we haven't tried too many times
        if (state.get('sql_error') and 
            state.get('sql_correction_attempts', 0) < 2 and
            state.get('sql_results') is None):
            return "correct"
        else:
            return "continue"
    
    def _correct_sql_node(self, state: MultiDatasetState) -> Dict[str, Any]:
        """
        Node: Correct SQL
        Attempts to fix SQL errors using LLM analysis of the error and schema
        """
        logger.info("🔧 Attempting SQL correction...")
        
        # Get detailed schema information for correction
        selected_dataset_info = []
        for dataset in state['available_datasets']:
            if dataset['name'] in state['selected_datasets']:
                selected_dataset_info.append(dataset)
        
        # Build detailed schema with exact column names
        schema_details = []
        for dataset in selected_dataset_info:
            schema_info = f"""
TABLE: '{dataset['parquet_path']}'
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
3. Ensure table paths are correct
4. Fix any syntax errors

INSTRUCTIONS:
- Use the EXACT column names from the schema above
- Enclose column names with spaces or special characters in double quotes
- Keep the same logic and intent as the original query
- Only fix the technical errors, don't change the query purpose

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
            
            logger.info(f"✅ SQL correction attempt #{attempts} completed")
            logger.info(f"🔄 Corrected SQL: {corrected_sql}")
            
            return {
                **state,
                "generated_sql": corrected_sql,  # Replace the failed SQL with corrected version
                "corrected_sql": corrected_sql,
                "sql_correction_attempts": attempts,
                "sql_error": None  # Clear the error to allow retry
            }
            
        except Exception as e:
            logger.error(f"❌ Error in SQL correction: {str(e)}")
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
        logger.info("💬 Generating final answer...")
        
        # Prepare context
        context_parts = [
            f"USER QUERY: {state['user_query']}",
            f"\nDATASET SELECTION:",
            f"- Selected: {', '.join(state['selected_datasets'])}",
            f"- Reasoning: {state['dataset_selection_reasoning']}",
            f"- Multi-dataset join: {state['needs_join']}",
            f"\nGENERATED SQL:\n{state['generated_sql']}"
        ]
        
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
You are a data analyst. Answer the user's query based on the multi-dataset analysis results.

CONTEXT:
{full_context}

Provide a comprehensive answer that:
1. Directly answers the user's question
2. Explains which datasets were used and why
3. Highlights any insights from combining multiple datasets (if applicable)
4. Mentions any SQL corrections that were made (if applicable)
5. Mentions any limitations or caveats

Keep the response clear and actionable.
"""
        
        try:
            messages = [SystemMessage(content=prompt)]
            response = self.llm.invoke(messages)
            final_answer = response.content.strip()
            
            logger.info("✅ Final answer generated successfully")
            return {**state, "final_answer": final_answer}
            
        except Exception as e:
            logger.error(f"❌ Error generating final answer: {str(e)}")
            return {
                **state, 
                "final_answer": f"Error generating response: {str(e)}\n\nRaw results: {state.get('sql_results', 'No results')}"
            }
    
    def process_query(self, user_query: str, debug: bool = False) -> str:
        """
        Process a user query through the complete multi-dataset workflow
        
        Args:
            user_query: The user's question
            debug: If True, print debug information
            
        Returns:
            Final answer string
        """
        if debug:
            self.debug_datasets()
        
        logger.info(f"🚀 Starting multi-dataset query processing for: '{user_query[:50]}...'")
        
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
            corrected_sql=None
        )
        
        # Run the workflow
        final_state = self.workflow.invoke(initial_state)
        
        logger.info("✅ Multi-dataset query processing completed")
        return final_state["final_answer"]
    
    def debug_datasets(self) -> None:
        """Debug function to examine all available datasets"""
        try:
            print(f"\n🔍 DEBUG: Examining datasets in {self.data_folder}...")
            
            parquet_files = list(self.data_folder.glob("*.parquet"))
            print(f"📁 Found {len(parquet_files)} parquet files")
            
            for parquet_file in parquet_files:
                print(f"\n📊 Dataset: {parquet_file.name}")
                
                # Check for description file
                desc_patterns = [
                    parquet_file.with_suffix('.txt'),
                    parquet_file.parent / f"{parquet_file.stem}_description.txt"
                ]
                
                desc_found = False
                for desc_path in desc_patterns:
                    if desc_path.exists():
                        print(f"  📝 Description: {desc_path.name}")
                        desc_found = True
                        break
                
                if not desc_found:
                    print(f"  ❌ No description file found")
                
                # Basic data info
                try:
                    conn = duckdb.connect()
                    row_count = conn.execute(f"SELECT COUNT(*) FROM '{parquet_file}'").fetchone()[0]
                    schema = conn.execute(f"DESCRIBE SELECT * FROM '{parquet_file}' LIMIT 0").fetchall()
                    
                    print(f"  📏 Rows: {row_count}")
                    print(f"  📋 Columns: {[col[0] for col in schema]}")
                    
                    conn.close()
                    
                except Exception as e:
                    print(f"  ❌ Error reading data: {str(e)}")
            
        except Exception as e:
            print(f"❌ Debug error: {str(e)}")
    
    def get_workflow_visualization(self) -> str:
        """Return a text representation of the multi-dataset workflow"""
        return """
🧠 Multi-Dataset Query Processing Workflow:

1. 🔍 DISCOVER_DATASETS
   ├── Scan data folder for parquet files
   ├── Find corresponding description files
   ├── Load metadata (schema, row counts, samples)
   └── Build available datasets catalog

2. 🎯 SELECT_DATASETS  
   ├── Input: User query + Available datasets catalog
   ├── LLM: Analyze relevance of each dataset
   ├── Determine if joining/combining is needed
   └── Output: Selected datasets + join strategy

3. 🔧 GENERATE_SQL
   ├── Input: User query + Selected datasets + Schemas
   ├── Handle single-table or multi-table scenarios
   ├── Generate appropriate JOIN/UNION queries
   └── Output: DuckDB-compatible SQL

4. ⚡ EXECUTE_SQL
   ├── Execute SQL against selected datasets
   ├── Handle cross-dataset operations
   └── Format results for analysis

5. 🛠️ CORRECT_SQL (if needed)
   ├── Triggered when SQL execution fails
   ├── LLM analyzes error + schema to fix issues
   ├── Common fixes: column name quoting, spelling
   └── Max 2 correction attempts before giving up

6. 💬 GENERATE_ANSWER
   ├── Input: All context + Results
   ├── Explain dataset selection reasoning
   ├── Provide comprehensive multi-dataset insights
   └── Output: Final answer with context

Flow: discover_datasets → select_datasets → generate_sql → execute_sql 
                                                              ↓ (if error)
      generate_answer ← execute_sql (retry) ← correct_sql ←────┘
        """

# Utility functions for collection validation
def validate_collection_structure(collection_name: str = "test") -> bool:
    """Validate that the collection folder structure is correct"""
    collection_path = Path(collection_name)
    
    print(f"\n🔍 Validating collection structure for '{collection_name}'...")
    
    issues = []
    
    if not collection_path.exists():
        issues.append(f"❌ Collection folder '{collection_name}' does not exist")
        return False
    
    if not collection_path.is_dir():
        issues.append(f"❌ '{collection_name}' is not a directory")
        return False
    
    # Find parquet files
    parquet_files = list(collection_path.glob("*.parquet"))
    if not parquet_files:
        issues.append(f"❌ No parquet files found in '{collection_name}' folder")
    else:
        print(f"✅ Found {len(parquet_files)} parquet file(s):")
        for pf in parquet_files:
            print(f"   📊 {pf.name}")
    
    # Check for description files (deduplicate to avoid counting same file twice)
    description_files = list(set(list(collection_path.glob("*description*.txt")) + list(collection_path.glob("*.txt"))))
    if description_files:
        print(f"✅ Found {len(description_files)} description file(s):")
        for df in sorted(description_files):
            print(f"   📝 {df.name}")
    else:
        issues.append(f"⚠️ No description files found in '{collection_name}' folder")
    
    # Validate parquet files can be read
    for parquet_file in parquet_files:
        try:
            conn = duckdb.connect()
            conn.execute(f"SELECT COUNT(*) FROM '{parquet_file}'").fetchone()
            conn.close()
            print(f"✅ {parquet_file.name} is readable")
        except Exception as e:
            issues.append(f"❌ Cannot read {parquet_file.name}: {str(e)}")
    
    if issues:
        print("\n❌ Validation issues found:")
        for issue in issues:
            print(f"  {issue}")
        return False
    else:
        print("\n✅ Collection structure validation passed!")
        return True

def show_collection_info(collection_name: str = "test") -> None:
    """Show detailed information about the collection"""
    collection_path = Path(collection_name)
    
    if not collection_path.exists():
        print(f"❌ Collection '{collection_name}' does not exist")
        return
    
    print(f"\n📁 Collection Information: {collection_name}")
    print("="*50)
    
    try:
        parquet_files = list(collection_path.glob("*.parquet"))
        
        for parquet_file in parquet_files:
            print(f"\n📊 Dataset: {parquet_file.name}")
            
            # Basic stats
            conn = duckdb.connect()
            try:
                row_count = conn.execute(f"SELECT COUNT(*) FROM '{parquet_file}'").fetchone()[0]
                schema = conn.execute(f"DESCRIBE SELECT * FROM '{parquet_file}' LIMIT 0").fetchall()
                
                print(f"  📏 Rows: {row_count:,}")
                print(f"  📋 Columns ({len(schema)}): {', '.join([col[0] for col in schema])}")
                
                # Show sample data
                sample = conn.execute(f"SELECT * FROM '{parquet_file}' LIMIT 2").fetchall()
                if sample:
                    print(f"  📝 Sample data:")
                    columns = [col[0] for col in schema]
                    for i, row in enumerate(sample):
                        print(f"    Row {i+1}:")
                        for col, val in zip(columns, row):
                            val_str = str(val)[:50] + "..." if len(str(val)) > 50 else str(val)
                            print(f"      {col}: {val_str}")
                
            finally:
                conn.close()
            
            # Check for description file
            description_patterns = [
                parquet_file.with_suffix('.txt'),
                parquet_file.parent / f"{parquet_file.stem}_description.txt"
            ]
            
            for desc_path in description_patterns:
                if desc_path.exists():
                    print(f"  📄 Description file: {desc_path.name}")
                    with open(desc_path, 'r', encoding='utf-8') as f:
                        desc_preview = f.read()[:200]
                        print(f"  📖 Description preview: {desc_preview}...")
                    break
            else:
                print(f"  ⚠️ No description file found")
        
    except Exception as e:
        print(f"❌ Error analyzing collection: {str(e)}")

# Usage example for multi-dataset scenario
def main_multi_dataset():
    """Example usage for multi-dataset processing with hardcoded 'test' collection"""
    
    # Load environment variables
    load_dotenv()
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    if not OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY environment variable not set")
    
    # Validate collection structure first
    if not validate_collection_structure("test"):
        print("\n❌ Collection validation failed. Please check your folder structure:")
        print("Expected structure:")
        print("  collections/")
        print("  ├── processor.py")
        print("  └── test/")
        print("      ├── HealNow Queries.parquet")
        print("      └── HealNow Queries_description.txt")
        return
    
    # Initialize the multi-dataset processor
    # Hardcoded to use 'test' collection folder
    data_folder = "./test"
    
    processor = MultiDatasetQueryProcessor(
        data_folder=data_folder,
        openai_api_key=OPENAI_API_KEY,
        llm_model="gpt-4o-mini",
        temperature=0.1
    )
    
    # Print workflow structure
    print(processor.get_workflow_visualization())
    
    # Example queries specific to your HealNow dataset
    example_queries = [
        "What are the most common types of queries in the HealNow dataset?",
        "Show me queries related to mental health",
        "Compare the performance of Julius vs other models",
        "What categories are most frequently asked about?",
        "How many queries are there in total?",
        "Show me the ground truth answers for anxiety-related queries"
    ]
    
    print("\n" + "="*70)
    print("🏥 HealNow Multi-Dataset Query Processing System Ready")
    print(f"📁 Using collection folder: {data_folder}")
    print("="*70)
    
    # Interactive mode
    while True:
        print(f"\nExample queries for your HealNow collection:")
        for i, query in enumerate(example_queries, 1):
            print(f"  {i}. {query}")
        
        user_input = input(f"\n💬 Enter your query ('info' for collection details, 'debug' for dataset info, 'quit' to exit): ").strip()
        
        if user_input.lower() in ['quit', 'exit', 'q']:
            print("👋 Goodbye!")
            break
        
        if user_input.lower() == 'info':
            show_collection_info("test")
            continue
            
        if user_input.lower() == 'debug':
            processor.debug_datasets()
            continue
        
        if not user_input:
            print("❌ Please enter a valid query")
            continue
        
        try:
            print(f"\n🔄 Processing query on 'test' collection: '{user_input}'...")
            answer = processor.process_query(user_input)
            
            print("\n" + "="*70)
            print("📊 HEALNOW QUERY RESULTS")
            print("="*70)
            print(answer)
            print("="*70)
            
        except Exception as e:
            print(f"❌ Error processing query: {str(e)}")
            logger.exception("Detailed error information:")

if __name__ == "__main__":
    main_multi_dataset()