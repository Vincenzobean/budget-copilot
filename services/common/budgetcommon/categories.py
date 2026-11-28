"""Spending/income categories, aligned with BLS Consumer Expenditure Survey major groups
so peer comparisons line up category by category."""

EXPENSE_CATEGORIES: dict[str, str] = {
    "housing": "Housing (rent/mortgage)",
    "utilities": "Utilities, phone, internet",
    "food_home": "Groceries",
    "food_away": "Dining out",
    "transportation": "Transportation",
    "healthcare": "Healthcare",
    "insurance": "Personal insurance",
    "entertainment": "Entertainment",
    "apparel": "Apparel",
    "education": "Education",
    "personal_care": "Personal care",
    "debt": "Debt payments",
    "savings": "Savings / investing",
    "other": "Other",
}

INCOME_CATEGORIES: dict[str, str] = {
    "salary": "Salary / wages",
    "freelance": "Freelance / side income",
    "other_income": "Other income",
}

# Categories the rebalancer is allowed to cut first when covering a shortfall.
DISCRETIONARY = ["food_away", "entertainment", "apparel", "personal_care", "other", "savings"]
# Never proposed for cuts (fixed obligations).
ESSENTIAL = ["housing", "utilities", "healthcare", "insurance", "debt"]

AGE_BRACKETS = ["under_25", "25_34", "35_44", "45_54", "55_64", "65_plus"]
REGIONS = ["northeast", "midwest", "south", "west"]
OCCUPATIONS = [
    "managers_professionals",
    "technical_sales_clerical",
    "service",
    "construction_mechanics",
    "operators_laborers",
    "self_employed",
    "retired",
]
