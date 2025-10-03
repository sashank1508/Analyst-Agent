from faker import Faker
import pandas as pd
import random

fake = Faker()

feedback_data = []

for _ in range(1000):
    feedback_data.append({
        "feedback_id": fake.uuid4(),
        "customer_name": fake.name(),
        "email": fake.email(),
        "product": fake.word().capitalize(),
        "rating": random.randint(1, 5),
        "feedback_text": fake.sentence(nb_words=12),
        "submitted_on": fake.date_this_year()
    })

df_feedback = pd.DataFrame(feedback_data)

# Save to Excel (single sheet)
df_feedback.to_excel("customer_feedback.xlsx", sheet_name="Feedback", index=False)
