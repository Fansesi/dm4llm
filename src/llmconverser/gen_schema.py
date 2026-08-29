import json

from pydantic import BaseModel


class LLMResponse(BaseModel):
    internal_thought: str
    spoken_dialogue: str
    physical_action: str


if __name__ == "__main__":
    print(json.dumps(LLMResponse.model_json_schema(), indent=2))
