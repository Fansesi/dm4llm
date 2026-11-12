import json
import re
import sys

from loguru import logger
from openai import OpenAI

# Configure loguru for clean, informative output
logger.remove()
logger.add(
    sys.stderr,
    format="<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | <level>{message}</level>",
)

schema = {
    "schema": {
        "type": "object",
        "properties": {
            "dialogue": {"type": "string"},
            "tool_call": {"type": "string"},
        },
        "required": ["dialogue", "tool_call"],
        "additionalProperties": False,
    }
}


def sanitize(response: str):
    sanitized_string = response.strip().replace("\\'", "'")
    return json.loads(sanitized_string)


def extract_tool_calls(text):
    def cast(v):
        try:
            return int(v)
        except:
            try:
                return float(v)
            except:
                return {"true": True, "false": False}.get(
                    v.lower(), v.strip("'\"")
                )

    return [
        {
            "name": name,
            "arguments": {
                k: cast((v1 or v2).strip())
                for k, v1, v2 in re.findall(
                    r'(\w+):(?:<\|"\|>(.*?)<\|"\|>|([^,}]*))', args
                )
            },
        }
        for name, args in re.findall(
            r"<\|tool_call>call:(\w+)\{(.*?)\}<tool_call\|>", text, re.DOTALL
        )
    ]


def get_weather(location: str, unit: str = "celsius") -> str:
    """Mock implementation of the target tool."""
    logger.debug(
        f"Executing get_weather for location='{location}' in unit='{unit}'"
    )
    # In a real environment, an external API call would occur here
    return json.dumps(
        {
            "location": location,
            "temperature": 25,
            "unit": unit,
            "condition": "Sunny",
        }
    )


def main():
    logger.info("Initializing OpenAI client bound to local llama.cpp server.")
    client = OpenAI(
        base_url="http://localhost:9931/v1", api_key="sk-no-key-required"
    )

    # Define the tool schema
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "Retrieve the current weather conditions for a specified location.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "location": {
                            "type": "string",
                            "description": "The city and country, e.g., Antalya, Türkiye",
                        },
                        "unit": {
                            "type": "string",
                            "enum": ["celsius", "fahrenheit"],
                        },
                    },
                    "required": ["location"],
                },
            },
        }
    ]

    messages = [
        {
            "role": "system",
            "content": r"""You are a helpful assistant. Use the provided tools when necessary to answer the user's queries.""",
            # "content": r"""You are a helpful assistant. Use the provided tools when necessary to answer the user's queries. Provide a valid JSON ready to transform into a python dictionary with keys "dialogue" meaning what you'd like to say out loud, and a "tool_call" key for me to parse your call to any available tool. Put your tool calls inside <\|tool_call> and <tool_call\|> tags. You don't need to put triple ticks anywhere to indicate this is json.""",
        },
        {
            "role": "user",
            "content": "What is the weather like in Antalya, Türkiye right now?",
        },
    ]

    model_id = "ggml-org/gemma-4-E4B-it-GGUF:Q4_0"
    logger.info(f"Dispatching initial prompt to model: {model_id}")

    try:
        response = client.chat.completions.create(
            model=model_id,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            temperature=0.7,
            # response_format={"type": "json_schema", "json_schema": schema},
        )
    except Exception as e:
        logger.error(f"Inference pipeline failed: {e}")
        return

    message = response.choices[0].message
    # extracted_tool_call = extract_tool_calls(
    #     sanitize(message.content)["tool_call"]
    # )
    breakpoint()

    if message.tool_calls:
        logger.info(
            f"Tool call requested by model. Total calls: {len(message.tool_calls)}"
        )
        for tool_call in message.tool_calls:
            logger.info(f"Function targeted: {tool_call.function.name}")
            args = json.loads(tool_call.function.arguments)
            logger.info(f"Parsed arguments: {args}")

            if tool_call.function.name == "get_weather":
                # Execute the underlying python function
                result = get_weather(**args)

                # Append both the model's tool call request and the tool execution result
                messages.append(
                    {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "get_weather",
                                    "arguments": {"location": "Tokyo, JP"},
                                }
                            }
                        ],
                        "tool_responses": [
                            {
                                "name": "get_weather",
                                "response": response,
                            }
                        ],
                    }
                )

                logger.info(
                    "Transmitting tool execution results back to the model for final synthesis."
                )
                final_response = client.chat.completions.create(
                    model=model_id,
                    messages=messages,
                    temperature=0.0,
                    response_format={
                        "type": "json_schema",
                        "json_schema": schema,
                    },
                )
                logger.success(
                    f"Final Model Output:\n{final_response.choices[0].message.content}"
                )
            else:
                logger.warning(
                    f"Unrecognized tool call: {tool_call.function.name}"
                )
    else:
        logger.warning("No tool calls were generated by the model.")
        logger.info(f"Standard output: {message.content}")


if __name__ == "__main__":
    main()
