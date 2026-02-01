import requests
import os
import yaml
import logging
from jinja2 import Template

logger = logging.getLogger("smiledesk-agent")

BACKEND_API = os.getenv("BACKEND_API", "http://localhost:8000")
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY", "")

def format_prompt(prompt_template: str, variables: dict) -> str:
    jinja_template = Template(prompt_template)
    prompt_to_render = jinja_template.render(**variables)
    final_prompt = prompt_to_render
    return final_prompt



class PromptManager:
    def __init__(self, prompt_file_path: str = None, org_id: str = None):
        self.prompt_file = None
        if org_id:
            self.prompt_file = self.load_prompts_from_api(org_id)
        elif prompt_file_path:
            try:
                with open(prompt_file_path, "r") as f:
                    self.prompt_file = yaml.safe_load(f)
            except FileNotFoundError:
                print(f"Prompt file not found: {prompt_file_path}")
                raise FileNotFoundError(f"Prompt file not found: {prompt_file_path}")

    @staticmethod
    def load_prompts_from_api(org_id: str):
        """
        Load prompts from backend API using internal endpoint.
        
        Note: System prompts are now included in the org config endpoint.
        This method attempts to load from internal config endpoint.
        """
        headers = {}
        if INTERNAL_API_KEY:
            headers["X-Internal-API-Key"] = INTERNAL_API_KEY
        
        # Use internal config endpoint which includes AI receptionist config
        url = f"{BACKEND_API}/internal/{org_id}/config"
        try:
            response = requests.get(url, headers=headers, timeout=10)
            if response.status_code == 200:
                config_data = response.json()
                # Extract system prompt from AI receptionist config if available
                ai_config = config_data.get("ai_receptionist", {})
                system_prompt = ai_config.get("system_prompt_override") or ai_config.get("default_greeting", "")
                # Return in expected format (empty dict if no prompts found)
                if system_prompt:
                    return {"system_prompt": system_prompt}
                return {}
            else:
                logger.warning(f"Failed to load prompts from API: {response.status_code}")
                return {}
        except Exception as e:
            logger.warning(f"Error loading prompts from API: {e}")
            return {}

    def get_prompt_with_variables(self, prompt_key: str, variables: dict) -> str:
        if not self.prompt_file:
            raise ValueError("Prompt file not loaded.")
        prompt_data = self.prompt_file.get(prompt_key, {})
        template = prompt_data.get("template", "")
        required_variables = prompt_data.get("variables", [])

        missing_variables = [var for var in required_variables if var not in variables]
        if missing_variables:
            raise ValueError(
                f"Missing variables for prompt '{prompt_key}': {missing_variables}"
            )

        return format_prompt(template, variables)
