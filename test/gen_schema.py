import json

from pydantic import BaseModel, Field


class LLMResponse(BaseModel):
    internal_thought: str
    spoken_dialogue: str
    physical_action: str
    test_int: int = Field(ge=1, le=100)


if __name__ == "__main__":
    print(json.dumps(LLMResponse.model_json_schema(), indent=2))
