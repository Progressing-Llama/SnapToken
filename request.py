import json
import requests

# -- CONFIGURATION --
PROXY_URL = "http://localhost:8000/v1/chat/completions"
TARGET_API_URL = "https://openrouter.ai/api/v1/chat/completions" # Or any other compatible API
MODEL = "google/gemini-2.5-flash"
# Set your OpenAI API key here
# IMPORTANT: Do not hardcode keys in production code. Use environment variables.
API_KEY = "API_KEY_HERE"

def calculate_word_count(history):
    """Calculates the total word count of the message history."""
    total_words = 0
    for msg in history:
        content = msg.get("content", "")
        # Handle vision model content which can be a list
        if isinstance(content, list):
            for item in content:
                if item.get("type") == "text":
                    total_words += len(item.get("text", "").split())
        elif isinstance(content, str):
            total_words += len(content.split())
    return total_words

def main():
    """
    Main function to run the interactive chat loop.
    """
    message_history = []
    print("Starting interactive chat. Type 'done' to exit.")

    while True:
        user_input = input("You: ")
        if user_input.lower() == 'done':
            break

        # Add user message to history
        message_history.append({"role": "user", "content": user_input})

        # -- PREPARE THE REQUEST --
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}",
            "X-Target-Url": TARGET_API_URL
        }

        payload = {
            "model": MODEL,
            "messages": message_history,
            "stream": False # Streaming is also supported
        }

        # -- SEND THE REQUEST --
        try:
            response = requests.post(PROXY_URL, headers=headers, json=payload)
            response.raise_for_status() # Raise an exception for bad status codes

            # -- PROCESS THE RESPONSE --
            response_data = response.json()
            assistant_message = response_data['choices'][0]['message']['content']
            
            print(f"Assistant: {assistant_message}")

            # Add assistant's response to history
            message_history.append({"role": "assistant", "content": assistant_message})
            
            # -- PRINT WORD COUNT --
            total_words = calculate_word_count(message_history)
            print(f"\n--- Total Conversation Word Count: {total_words} ---\n")

        except requests.exceptions.RequestException as e:
            print(f"An error occurred: {e}")
            # Remove the last user message from history if the request failed
            message_history.pop()
        except (KeyError, IndexError):
            print("Could not parse the assistant's response.")
            # Remove the last user message from history if parsing failed
            message_history.pop()


if __name__ == "__main__":
    main()
