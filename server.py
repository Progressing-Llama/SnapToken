import base64
import io

import requests
import tiktoken
from PIL import Image, ImageDraw, ImageFont
from flask import Flask, request, Response, stream_with_context

# Initialize Flask App
app = Flask(__name__)

# Image Generation Settings
TILE_SIZE = 512
FONT_SIZE = 14
PADDING = 20

class TextToImageOptimizer:
    def __init__(self):
        try:
            self.font = ImageFont.truetype("arial.ttf", FONT_SIZE)
        except IOError:
            try:
                self.font = ImageFont.truetype("DejaVuSans.ttf", FONT_SIZE)
            except IOError:
                self.font = ImageFont.load_default()
                print("Warning: Using default PIL font.")

    def wrap_text(self, text, max_width, draw):
        lines = []
        words = text.split()
        current_line = []

        for word in words:
            test_line = ' '.join(current_line + [word])
            bbox = draw.textbbox((0, 0), test_line, font=self.font)
            width = bbox[2] - bbox[0]

            if width <= max_width:
                current_line.append(word)
            else:
                if current_line:
                    lines.append(' '.join(current_line))
                    current_line = [word]
                else:
                    lines.append(word)
                    current_line = []

        if current_line:
            lines.append(' '.join(current_line))
        return lines

    def calculate_layout(self, text):
        dummy_img = Image.new('RGB', (100, 100))
        draw = ImageDraw.Draw(dummy_img)

        # Layout strategies: (Width Tiles, Height Tiles)
        layouts = [(1, 1), (1, 2), (2, 1), (2, 2), (2, 3), (3, 3)]

        for w_tiles, h_tiles in layouts:
            pixel_w = w_tiles * TILE_SIZE
            pixel_h = h_tiles * TILE_SIZE
            writable_w = pixel_w - (PADDING * 2)
            writable_h = pixel_h - (PADDING * 2)

            lines = self.wrap_text(text, writable_w, draw)

            bbox = draw.textbbox((0, 0), "Ag", font=self.font)
            line_height = bbox[3] - bbox[1]
            line_spacing = 4
            total_text_height = len(lines) * (line_height + line_spacing)

            if total_text_height <= writable_h:
                return (w_tiles, h_tiles), lines, pixel_w, pixel_h

        return (3, 3), lines, 3*TILE_SIZE, 3*TILE_SIZE

    def generate_image(self, text):
        (w_tiles, h_tiles), lines, img_w, img_h = self.calculate_layout(text)
        img = Image.new('RGB', (img_w, img_h), color='white')
        draw = ImageDraw.Draw(img)

        y_text = PADDING
        bbox = draw.textbbox((0, 0), "Ag", font=self.font)
        line_height = bbox[3] - bbox[1]
        line_spacing = 4

        for line in lines:
            draw.text((PADDING, y_text), line, font=self.font, fill='black')
            y_text += line_height + line_spacing

        buffered = io.BytesIO()
        img.save(buffered, format="PNG")
        img_str = base64.b64encode(buffered.getvalue()).decode("utf-8")

        tile_count = w_tiles * h_tiles
        return img_str, tile_count, img_w, img_h

# ------------------------------------------------------------------
# 1. MIDDLEWARE LOGIC
# ------------------------------------------------------------------
def visualize_prompt(messages):
    """
    Reconstructs the raw prompt from the messages array.
    """
    formatted_prompt = ""
    for msg in messages:
        role = msg.get("role", "unknown")
        content = msg.get("content", "")
        # Handle content that might be a list (for vision models)
        if isinstance(content, list):
            for item in content:
                if item.get("type") == "text":
                    formatted_prompt += f"<|im_start|>{role}\n{item.get('text', '')}<|im_end|>\n"
        else:
            formatted_prompt += f"<|im_start|>{role}\n{content}<|im_end|>\n"

    formatted_prompt += "<|im_start|>assistant"
    return formatted_prompt


def count_tokens(prompt_string, model="gpt-4o"):
    """
    Counts tokens using tiktoken.
    """
    try:
        encoding = tiktoken.encoding_for_model(model)
    except KeyError:
        encoding = tiktoken.get_encoding("cl100k_base")
    return len(encoding.encode(prompt_string))


# ------------------------------------------------------------------
# 2. PROXY ENDPOINT
# ------------------------------------------------------------------
@app.route('/v1/chat/completions', methods=['POST'])
def proxy():
    # 1. Parse incoming data
    data = request.get_json()
    if not data:
        return "Invalid JSON", 400

    # 2. Extract Dynamic Configuration from Headers
    target_url = request.headers.get("X-Target-Url", "https://api.openai.com/v1/chat/completions")
    upstream_headers = {
        key: value for key, value in request.headers.items()
        if key.lower() not in ['host', 'content-length']
    }

    # 4. Extract Payload Parameters
    messages = data.get("messages", [])
    model = data.get("model", "gpt-4o")
    is_streaming = data.get("stream", False)

    # -------------------------------------------------------
    # INSPECTION / MIDDLEWARE
    # -------------------------------------------------------
    try:
        raw_view = visualize_prompt(messages)
        token_count = count_tokens(raw_view, model)
        word_count = len(raw_view.split())

        # Check if word count exceeds the threshold
        if word_count > 750:
            print(f"Word count ({word_count}) exceeds 750. Converting to image.")
            optimizer = TextToImageOptimizer()
            # We pass the raw text view to the image generator
            img_str, tile_count, img_w, img_h = optimizer.generate_image(raw_view)

            # Extract the last user message (which is the actual prompt)
            last_user_message_content = "Could not find the last user message."
            for msg in reversed(messages):
                if msg.get("role") == "user":
                    # Handle both string and list content
                    content = msg.get("content", "")
                    if isinstance(content, list):
                        # Find the text part in the content list
                        for item in content:
                            if item.get("type") == "text":
                                last_user_message_content = item.get("text", "")
                                break
                    else:
                        last_user_message_content = content
                    break
            
            # Preserve the system prompt, if it exists
            system_prompt = None
            for msg in messages:
                if msg.get("role") == "system":
                    system_prompt = msg
                    break

            # Construct the new message payload for the vision model
            new_messages = []
            if system_prompt:
                new_messages.append(system_prompt)

            new_messages.append({
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/png;base64,{img_str}"
                        }
                    },
                    {
                        "type": "text",
                        "text": "The user's full conversation history is in the image. Please use it as context to answer the following prompt:\n\n" + last_user_message_content
                    }
                ]
            })
            
            # Overwrite the original messages with our new payload
            data["messages"] = new_messages
            # Ensure a vision-capable model is used
            data["model"] = "gpt-4o"
            model = "gpt-4o" # Update local variable for logging
            print(f"Image generated ({img_w}x{img_h}, {tile_count} tiles). Payload updated for vision model.")

        print(f"\n--- INTERCEPTED REQUEST ---")
        print(f"Target URL: {target_url}")
        print(f"Model: {model} | Streaming: {is_streaming}")
        print(f"Input Tokens: {token_count} | Word Count: {word_count}")
        print("---------------------------\n")

    except Exception as e:
        print(f"Middleware Error (Non-blocking): {e}")

    # -------------------------------------------------------
    # FORWARDING logic
    # -------------------------------------------------------
    try:
        upstream_response = requests.post(
            target_url,
            json=data,
            headers=upstream_headers,
            stream=is_streaming
        )
    except requests.exceptions.RequestException as e:
        return Response(f"Upstream Error: {e}", status=502)

    if upstream_response.status_code != 200:
        return Response(
            upstream_response.content,
            status=upstream_response.status_code,
            content_type=upstream_response.headers.get('Content-Type')
        )

    # -------------------------------------------------------
    # RESPONSE HANDLING
    # -------------------------------------------------------
    if is_streaming:
        def generate():
            for chunk in upstream_response.iter_content(chunk_size=1024):
                if chunk:
                    yield chunk
        return Response(
            stream_with_context(generate()),
            content_type=upstream_response.headers.get('Content-Type')
        )
    else:
        return Response(
            upstream_response.content,
            status=upstream_response.status_code,
            content_type=upstream_response.headers.get('Content-Type')
        )

if __name__ == '__main__':
    print("Starting Seamless Flask Proxy on port 8000...")
    print("Expecting 'X-Target-Url' header (defaults to OpenAI if missing)")
    app.run(host='0.0.0.0', port=8000)
