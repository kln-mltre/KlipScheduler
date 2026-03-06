import os
import json
from pathlib import Path
from groq import Groq
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("GROQ_API_KEY")
    
def clean_title(raw_title: str) -> str:
    """Derives a human-readable title string from a structured video filename.

    Strips the file extension and the leading clip index prefix (e.g., 'clip_01_')
    so that only the descriptive portion of the name is retained.

    Args:
        raw_title: Raw filename string, e.g. 'clip_01_mon_titre.mp4'.

    Returns:
        A cleaned, space-separated title string, e.g. 'mon titre'.
    """
    # Remove file extension by splitting on the first dot.
    name_only = raw_title.split('.')[0]

    parts = name_only.split('_')

    # Skip the first two underscore-delimited segments (convention: 'clip' + index)
    # so only the descriptive title words remain.
    cleaned = " ".join(parts[2:]) if len(parts) > 2 else " ".join(parts)

    return cleaned

def generate_viral_metadata(video_title: str, context_hint: str = "") -> dict:
    """Generates a TikTok caption and hashtag set for a given video title via the Groq API.

    Cleans the raw filename into a readable title, constructs a tone-specific system
    prompt, and queries the Groq LLM for a JSON-formatted response containing a
    description and hashtags. Falls back to safe defaults on any API or parse error.

    Args:
        video_title: Raw video filename or pre-cleaned title string.
        context_hint: Optional additional context passed to the model (default: "").

    Returns:
        A dict with keys 'description' (str) and 'hashtags' (str).
    """
    clean_name = clean_title(video_title)

    # Fallback used when the API call fails or returns unparseable content.
    default_result = {"description": "", "hashtags": "#viral #fyp"}

    client = Groq(api_key=API_KEY)

    # Prompt instructs the model to auto-detect language (French/English) and match
    # the casual, low-word-count style typical of viral short-form content.
    system_prompt = """
    You are a content creator on TikTok. 
    Your task is to write a caption for a tiktok clip based on his title.

    CRITICAL INSTRUCTIONS FOR TONE:
    1. **Detect the language** of the title (French or English) and write the caption in the SAME language.
    2. **Be Casual & Authentic:** Do NOT sound like an AI or a marketer. Write as if you are typing on a phone in a hurry.
    3. **Style:** - Use lowercase only, 
                - never make a sentence 3 words max and avoid determinents like "the", "a", "an" if possible (ou en français "le", "la", "un", "une")
                - if the title doesnt bring enough info write nothing in the description part give only the hashtags for exemple for a title like "the marchand" (a determinant and a name) you don't know if it's funny, sad, a tutorial etc so don't try something like "trop drole le marchand" because you simply don't know but if there is an adjective like "le marchand fou" you can make a litle comment based on the adjective "il est fou", "il a pété un cable"
                - for example if the video is about a cat you can say : "trop mignon le chat", if its about a fail you can say "le flop", if its about a rage reaction you can say "il a pété un cable" those are example only to show you the exact style to have but off course try to be the most diversified as possible and not always write the same thing
                - and if there is something like "part 2" in the title juste write "part 2" for the description part
    4. **Hashtags:** Provide 5-6 hashtags. Mix broad tags (like #fyp, #pourtoi) with specific niche tags found in the text.

    OUTPUT FORMAT:
    Reply ONLY with a valid JSON object:
    {
        "description": "your casual caption here",
        "hashtags": "#tag1 #tag2 #tag3..."
    }
    """

    user_prompt = f"VIDEO TITLE: {clean_name}\nContext: {context_hint}"

    try:
        completion = client.chat.completions.create(
            # llama-3.3-70b-versatile: strong multilingual instruction-following at low latency.
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            # temperature=0.7 balances caption creativity with stylistic consistency.
            temperature=0.7,
            # json_object mode guarantees a parseable response without markdown stripping.
            response_format={"type": "json_object"}
        )
        data = json.loads(completion.choices[0].message.content)
        return {
            "description": data.get("description", ""),
            "hashtags": data.get("hashtags", "#viral #fyp")
        }
    except Exception as e:
        print(f"[ERROR] AI metadata generation failed: {e}")
        return default_result

if __name__ == "__main__":
    test_title = "clip_06_le_plus_gros_gay.mp4"
    cleaned_title = clean_title(test_title)
    print(f"[INFO] Cleaned title: '{cleaned_title}'")

    metadata = generate_viral_metadata(cleaned_title)
    print("[INFO] Generated metadata:")
    print(json.dumps(metadata, indent=2, ensure_ascii=False))
    

