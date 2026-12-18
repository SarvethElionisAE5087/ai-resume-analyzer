"""Single-request smoke test for the configured Gemini model (uses API quota)."""

import os
import sys

from dotenv import load_dotenv
from google import genai
from google.genai import types
from gemini_utils import PRIMARY_MODEL

load_dotenv()
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

def main():
    api_key = os.getenv("GEMINI_API_KEY")
    model = PRIMARY_MODEL
    if not api_key:
        print("GEMINI_API_KEY is not configured.")
        return 1

    try:
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=int(os.getenv("GEMINI_TIMEOUT_MS", "45000"))),
        )
        response = client.models.generate_content(
            model=model,
            contents="Reply with exactly: GEMINI_OK",
            config={"automatic_function_calling": {"disable": True}},
        )
        print(f"{model}: {response.text or 'Empty response'}")
        return 0
    except Exception as error:
        print(f"{model}: smoke test failed ({type(error).__name__}).")
        print("Check server availability and project quota; no retry was attempted.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
