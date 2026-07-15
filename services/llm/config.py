import os
from dotenv import load_dotenv
from langchain_openai import AzureChatOpenAI

load_dotenv()

# -----------------------------
# Azure OpenAI Configuration
# -----------------------------
llm = AzureChatOpenAI(
    azure_deployment=os.getenv(
        "AZURE_LLM_DEPLOYMENT",
        "Llama-4-Maverick-17B-128E-Instruct-FP8"
    ),
    openai_api_version=os.getenv(
        "AZURE_OPENAI_API_VERSION",
        "2024-02-15-preview"
    ),
    api_key=os.getenv("MY_API_KEY"),
    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
    temperature=0.1,
)

# -----------------------------
# Retrieval Settings
# -----------------------------
TOP_K_PER_QUERY = 15
FINAL_DOCS_PER_QUERY = 6
MAX_TOTAL_CONTEXT_DOCS = 18

# -----------------------------
# Downstream service
# -----------------------------
RETRIEVAL_SERVICE_URL = os.getenv("RETRIEVAL_SERVICE_URL", "http://retrieval:8003")
