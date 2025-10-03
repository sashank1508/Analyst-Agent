from faker import Faker
import pandas as pd
import random

fake = Faker()

# Sheet 1: Users
users = []
for _ in range(500):
    users.append({
        "user_id": fake.uuid4(),
        "name": fake.name(),
        "email": fake.email(),
        "signup_date": fake.date_this_decade(),
        "country": fake.country()
    })
df_users = pd.DataFrame(users)

# Sheet 2: Products
products = []
for _ in range(200):
    products.append({
        "product_id": fake.uuid4(),
        "product_name": fake.word().capitalize(),
        "category": fake.random_element(["Electronics", "Clothing", "Books", "Toys", "Groceries"]),
        "price": round(random.uniform(5, 1000), 2),
        "in_stock": random.randint(0, 500)
    })
df_products = pd.DataFrame(products)

# Sheet 3: Orders
orders = []
for _ in range(700):
    orders.append({
        "order_id": fake.uuid4(),
        "user_id": fake.uuid4(),
        "product_id": fake.uuid4(),
        "order_date": fake.date_this_year(),
        "quantity": random.randint(1, 5),
        "total_price": round(random.uniform(20, 2000), 2)
    })
df_orders = pd.DataFrame(orders)

# Sheet 4: Employees
employees = []
for _ in range(300):
    employees.append({
        "employee_id": fake.uuid4(),
        "name": fake.name(),
        "department": fake.random_element(["HR", "Finance", "Engineering", "Sales", "Support"]),
        "hire_date": fake.date_between(start_date="-10y", end_date="today"),
        "salary": random.randint(30000, 150000)
    })
df_employees = pd.DataFrame(employees)

# Sheet 5: Transactions
transactions = []
for _ in range(1000):
    transactions.append({
        "transaction_id": fake.uuid4(),
        "account_number": fake.iban(),
        "transaction_date": fake.date_this_year(),
        "transaction_type": fake.random_element(["Credit", "Debit", "Transfer"]),
        "amount": round(random.uniform(50, 5000), 2),
        "status": fake.random_element(["Completed", "Pending", "Failed"])
    })
df_transactions = pd.DataFrame(transactions)

# Save to single Excel with multiple sheets
with pd.ExcelWriter("synthetic_data.xlsx", engine="xlsxwriter") as writer:
    df_users.to_excel(writer, sheet_name="Users", index=False)
    df_products.to_excel(writer, sheet_name="Products", index=False)
    df_orders.to_excel(writer, sheet_name="Orders", index=False)
    df_employees.to_excel(writer, sheet_name="Employees", index=False)
    df_transactions.to_excel(writer, sheet_name="Transactions", index=False)
