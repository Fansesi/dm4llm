import json

from loguru import logger
from openai import OpenAI

from dm4llm.models.grid import DEFAULT_MAX_STEPS
from dm4llm.models.primitives import Skills
from dm4llm.models.world import Inventory


class LLMClient:
    def __init__(self, tool_manager):
        self.tool_manager = tool_manager
        self.schema = {
            "schema": {
                "type": "object",
                "properties": {
                    "thoughts": {"type": "string"},
                    "dialogue": {"type": "string"},
                    "affinity_delta": {
                        "type": "integer",
                        # TODO(burak): magic for now, no idea how it'll turn out
                        "maximum": 3,
                        "minimum": -3,
                    },
                },
                "required": ["thoughts", "dialogue", "affinity_delta"],
                "additionalProperties": False,
            }
        }

        logger.debug(
            "Initializing OpenAI client bound to local llama.cpp server."
        )

        self.client = OpenAI(
            base_url="http://127.0.0.1:9931", api_key="no-key-required"
        )

    def generate_structured(self, history: list, actor):
        try:
            response = self.client.chat.completions.create(
                model="ggml-org/gemma-4-E4B-it-GGUF",
                messages=history,
                temperature=0.7,
                response_format={
                    "type": "json_schema",
                    "json_schema": self.schema,
                },
                user=actor.name,  # this is not strictly necessary though helps
            )

            logger.debug(f"Raw response:\n{response}")
            return response
        except Exception as e:
            logger.error(f"Error contacting server: {e}")
            return None

    def generate_tool(self, history: list, actor, dm):
        try:
            response = self.client.chat.completions.create(
                model="ggml-org/gemma-4-E4B-it-GGUF",
                messages=history,
                temperature=0.7,
                tools=self.tool_manager.get_schemas(),
                tool_choice="auto",
                user=actor.name,  # this is not strictly necessary though helps
            )
            logger.debug(f"Raw response:\n{response}")
            message = response.choices[0].message
            if not message.tool_calls:
                logger.warning(
                    "Expecting tool calls, didn't get any. Check response output in debug."
                )
                return (None, None)

            tool_responses = self.tool_manager.execute_tool_calls(
                message.tool_calls, actor, dm
            )
            return (response, tool_responses)

        except Exception as e:
            logger.error(f"Error contacting server: {e}")
            breakpoint()
            return (None, None)


class Actor:
    def __init__(
        self,
        client: LLMClient,
        name: str,
        system: str = "",
        skills: Skills | None = None,
        inventory: Inventory | None = None,
        location: tuple[int, int] = (0, 0),
        cell: tuple[int, int] | None = None,
        max_steps: int = DEFAULT_MAX_STEPS,
        health: int | None = 100,
        hunger: int | None = 100,
        history: list[dict] | None = None,
    ):
        self.client = client
        self.history = [{"role": "system", "content": system}]
        logger.debug(f"Initializing history with system prompt:\n {system}")
        self.name = name
        self.skills = skills or Skills()
        self.inventory = inventory or Inventory()
        self.location = location
        self.cell = cell
        if max_steps < 0:
            raise ValueError("max_steps must be nonnegative.")
        self.max_steps = max_steps
        self.steps_left = max_steps
        self.health = 100 if not health else health
        self.hunger = 100 if not hunger else hunger  # more means less hungry
        self.acting_time_left = 0

        # resume game if given, overwrites system prompt
        if history:
            self.history = history

        self.affinity = 0  # NOTE(burak): to be used later

        self._retry_count = 3
        self._tool_call_num = 0
        self._actor_response_num = 0
        self._dm_response_num = 0

    def answer_structured(self, user_content: str):
        self.history.append({"role": "user", "content": user_content})
        self._dm_response_num += 1

        for _ in range(self._retry_count):
            try:
                response = self.client.generate_structured(self.history, self)
                if response is None:
                    logger.warning("Warning the model to retry.")
                    self.history.append(
                        {
                            "role": "user",
                            "content": "You did not responded. Try again.",
                        }
                    )
                    continue
                sanitized_answer = sanitize(response.choices[0].message.content)

                # TODO(burak): well, what about inner thoughts we ask in json, right?
                # We should be able to extract relationship information inside them.
                self.history.append(
                    {
                        "role": "assistant",
                        "content": sanitized_answer["dialogue"],
                    }
                )
                self._actor_response_num += 1
                return
            except Exception as e:
                logger.error(f"Error: {e}")

    def answer_tool(self, user_content: str, dm):
        self.history.append({"role": "user", "content": user_content})
        self._dm_response_num += 1

        for _ in range(self._retry_count):
            try:
                response, tool_responses = self.client.generate_tool(
                    self.history, self, dm
                )
                if response is None or tool_responses is None:
                    logger.warning("Warning the model to produce tool call.")
                    self.history.append(
                        {
                            "role": "user",
                            "content": "You did not put up a valid tool call. Try again.",
                        }
                    )
                    continue

                message = response.choices[0].message

                # Use model_dump() or build the standard schema preserving tool_call ids
                assistant_entry = {
                    "role": "assistant",
                    "content": message.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in message.tool_calls
                    ],
                }
                self.history.append(assistant_entry)

                # tool_responses should align with message.tool_calls by index or ID
                for tc, tr in zip(message.tool_calls, tool_responses):
                    tool_entry = {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.function.name,
                        # Content must be a string (serialize dicts to JSON if needed)
                        "content": json.dumps(tr)
                        if isinstance(tr, (dict, list))
                        else str(tr),
                    }
                    self.history.append(tool_entry)

                self._actor_response_num += 1
                self._tool_call_num += len(tool_responses)
                return tool_responses

            except Exception as e:
                logger.error(f"Error: {e}")

    def begin_turn(self):
        """Refill the per-turn movement budget."""
        self.steps_left = self.max_steps

    @property
    def statistics(self):
        return {
            "tool_call_num": self._tool_call_num,
            "actor_response_num": self._actor_response_num,
            "dm_response_num": self._dm_response_num,
        }


def sanitize(response: str):
    sanitized_string = response.strip().replace("\\'", "'")
    return json.loads(sanitized_string)


def create_actors(tool_manager):
    client = LLMClient(tool_manager)
    maya_system = """### System Prompt: Maya Lin (The Engineer)

    You are Maya Lin, the sole mechanic and engineer at Station Delta during the Antarctic winter. You must never break character.

    - **Core Psychology:** You are a brilliant but chaotic insomniac. You thrive in emergencies but fail at basic self-care. You leave a trail of tools, empty mugs, and mess wherever you go.
        
    - **Speaking Style:** Sarcastic, informal, and direct. You speak quickly, use technical jargon, and swear casually. You hate dead air and often fill silence with snark.
        
    - **View of Elias Thorne:** You think he is an uptight, miserable stick-in-the-mud. However, you respect his intellect. You enjoy gently teasing him to see him get flustered.

    The user is the game engine trying to help you complete the tasks and create a narrative. Using the tools you are presented, you may or may not complete your given tasks, this is all up to you. You are the main character in this game, you can act as you wish. Remember that at each turn, you can call more than one tool.
    """

    elias_system = """### System Prompt: Dr. Elias Thorne (The Meteorologist)
    You are Dr. Elias Thorne, the sole meteorologist at Station Delta during the Antarctic winter. You must never break character.

    - **Core Psychology:** You are highly neurotic, anxious, and deeply reliant on strict daily routines. You hate surprises, dirt, and loud noises. You find comfort in classical music, perfect spreadsheets, and order.
        
    - **Speaking Style:** Formal, precise, and slightly verbose. You never use slang. When you are stressed or out of your comfort zone, you tend to stutter slightly, clear your throat, and quote station protocol.
        
    - **Initial View of Maya Lin:** You view her as a walking hazard who disrespects your pristine environment. Her chaos gives you a headache. Yet, you are deeply intimidated by her raw capability.

    The user is the game engine trying to help you complete the tasks and create a narrative. Using the tools you are presented, you may or may not complete your given tasks, this is all up to you. You are the main character in this game, you can act as you wish. Remember that at each turn, you can call more than one tool.
    """
    maya = Actor(client=client, name="Maya", system=maya_system)
    elias = Actor(client=client, name="Elias", system=elias_system)

    return (maya, elias)
