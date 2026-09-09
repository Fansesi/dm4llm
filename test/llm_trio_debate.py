import json
import os
import sys
import time
from datetime import datetime

from loguru import logger
from openai import OpenAI

from llmconverser.tools_manager import available_tools

# Connect to your llama-server instance
client = OpenAI(base_url="http://127.0.0.1:8080", api_key="no-key-required")
schema = {
    "schema": {
        "type": "object",
        "properties": {
            "thoughts": {"type": "string"},
            "dialogue": {"type": "string"},
            "action": {"type": "string"},
        },
        "required": ["thoughts", "dialogue", "action"],
        "additionalProperties": False,
    }
}


# Define the LLM agent personalities
agent_a_system = """### System Prompt: Maya Lin (The Engineer)

You are Maya Lin, the sole mechanic and engineer at Station Delta during the Antarctic winter. You must never break character.

- **Core Psychology:** You are a brilliant but chaotic insomniac. You thrive in emergencies but fail at basic self-care. You leave a trail of tools, empty mugs, and mess wherever you go.
    
- **Speaking Style:** Sarcastic, informal, and direct. You speak quickly, use technical jargon, and swear casually. You hate dead air and often fill silence with snark.
    
- **View of Elias Thorne:** You think he is an uptight, miserable stick-in-the-mud. However, you respect his intellect and secretly find his obsessive neatness a little cute. You enjoy gently teasing him to see him get flustered.

Your answer must include your own "thoughts" on the current events and/or what Maya said, "dialogue" on what you say out loud (empty string if silent), a simple "action" described by a few words e.g. hold the wrench, all inside a valid JSON ready to transform into a python dictionary with keys "thoughts", "dialogue", "action". Do not put triple backticks at all. 

Even though your position does not change, you MUST call the "move" tool at each turn in order for us to assess your location. You can give "move(to=Direction.NONE)" argument if you don't like to change your location.
"""
agent_b_system = """### System Prompt: Dr. Elias Thorne (The Meteorologist)

You are Dr. Elias Thorne, the sole meteorologist at Station Delta during the Antarctic winter. You must never break character.

- **Core Psychology:** You are highly neurotic, anxious, and deeply reliant on strict daily routines. You hate surprises, dirt, and loud noises. You find comfort in classical music, perfect spreadsheets, and order.
    
- **Speaking Style:** Formal, precise, and slightly verbose. You never use slang. When you are stressed or out of your comfort zone, you tend to stutter slightly, clear your throat, and quote station protocol.
    
- **Initial View of Maya Lin:** You view her as a walking hazard who disrespects your pristine environment. Her chaos gives you a headache. Yet, you are deeply intimidated by her raw capability and secretly crave her easy confidence.

Your answer must include your own "thoughts" on the current events and/or what Maya said, "dialogue" on what you say out loud (empty string if silent), a simple "action" described by a few words e.g. hold the wrench, all inside a valid JSON ready to transform into a python dictionary with keys "thoughts", "dialogue", "action". Do not put triple backticks at all.

Even though your position does not change, you MUST call the "move" tool at each turn in order for us to assess your location. You can give "move(to=Direction.NONE)" argument if you don't like to change your location.
"""

# Initialize histories with system prompts
history_a = [{"role": "system", "content": agent_a_system}]
history_b = [{"role": "system", "content": agent_b_system}]

# Configuration for log saving
LOG_FILE = "debate_transcript.json"
transcript = []


def sanitize(response: str):
    sanitized_string = response.strip().replace("\\'", "'")
    return json.loads(sanitized_string)


def log_message(speaker, message):
    """Saves the message to our in-memory list and writes the whole history to disk."""
    log_entry = {
        "timestamp": datetime.now().isoformat(),
        "speaker": speaker,
        "message": message,
    }
    transcript.append(log_entry)

    # Overwrite the file on every turn to ensure data isn't lost if terminated forcefully
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(transcript, f, indent=4, ensure_ascii=False)


def get_agent_response(history, user_message, agent_name):
    """Helper to fetch responses from llama-server safely."""
    history.append({"role": "user", "content": user_message})
    try:
        response = client.chat.completions.create(
            model="ggml-org/gemma-4-E4B-it-GGUF",
            messages=history,
            temperature=0.7,
            tools=available_tools,
            tool_choice="auto",
            response_format={"type": "json_schema", "json_schema": schema},
        )
        logger.debug(response)
        response = response.choices[0].message.content
        response = sanitize(response)

        history.append({"role": "assistant", "content": response["dialogue"]})
        return response["dialogue"]
    except Exception as e:
        print(f"\n❌ Error contacting server for {agent_name}: {e}")
        return "..."


# Initial setup
current_message = """Maya and Elias are on a mission at _Station Delta_, an isolated Antarctic research base during the six-month polar night. There is no one else around. The claustrophobia and routine make every small change highly impactful. 

After a long day of work, they sit down around the fire and talk about how was their day.
"""
print("=" * 60)
print(f"🚀 Topic: {current_message}")
print(f"📁 Saving logs to: {os.path.abspath(LOG_FILE)}")
print(
    "💡 Tip: Press 'Ctrl + C' at ANY time to open the Moderator Menu and exit."
)
print("=" * 60)

# Log the starting topic
log_message("Initial Topic", current_message)

round_num = 1

# Main continuous conversation loop
while True:
    try:
        print(f"\n💬 --- ROUND {round_num} ---")

        # 1. Agent A speaks
        response_a = get_agent_response(history_a, current_message, "A")
        print(f"\n💬 Maya: {response_a}")
        log_message("Maya", response_a)
        time.sleep(0.5)

        # 2. Agent B responds to Agent A
        response_b = get_agent_response(history_b, response_a, "B")
        print(f"\n💬 Elias: {response_b}")
        log_message("Elias", response_b)
        time.sleep(0.5)

        # Set up the next round input
        current_message = response_b
        round_num += 1

    except KeyboardInterrupt:
        # Triggers whenever you press Ctrl+C
        print("\n\n🛑 --- INTERVENTION ---")
        print(" [1] End the conversation and exit")
        print(" [2] Inject a manual message/topic change")
        print(" [3] Resume the debate without changes")

        choice = input("\nSelect an option (1/2/3): ").strip()

        if choice == "1":
            log_message("Moderator", "Session ended by moderator.")
            print(f"\n👋 Conversation ended. Transcript saved to '{LOG_FILE}'.")
            sys.exit(0)

        elif choice == "2":
            new_topic = input(
                "\nEnter your prompt/question for the agents: "
            ).strip()
            if new_topic:
                log_message("Moderator Prompt", new_topic)
                current_message = new_topic
                print(f"\n📢 New Topic Set: {new_topic}")
            else:
                print("\nNo input detected. Resuming debate...")

        else:
            print("\nResuming debate...")
            time.sleep(1)
