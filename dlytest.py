from flask import Flask, request, jsonify
from multiprocessing import Pool, TimeoutError
import subprocess
import glob
import os
import re
import tempfile

app = Flask(__name__)

MAX_PROCESSES = 5
TIMEOUT_PER_VIDEO = 25


# ---------- CLEANER ----------
def clean_youtube_caption(text: str) -> str:
    """
    Aggressively cleans raw YouTube captions:
    - removes timestamps <00:00:..>
    - removes <c> tags
    - removes Kind / Language metadata
    - removes >> and &gt;&gt;
    - removes [Music], [Applause], etc.
    - removes duplicate sentences
    - normalizes whitespace
    """

    # Remove timestamps like <00:00:14.960>
    text = re.sub(r"<\d\d:\d\d:\d\d\.\d+>", "", text)

    # Remove <c> tags
    text = re.sub(r"</?c>", "", text)

    # Remove Kind / Language metadata
    text = re.sub(r"Kind:\s*captions", "", text, flags=re.IGNORECASE)
    text = re.sub(r"Language:\s*[a-z\-]+", "", text, flags=re.IGNORECASE)

    # Remove speaker markers >> and HTML encoded &gt;&gt;
    text = re.sub(r">>|&gt;&gt;", "", text)

    # Remove [Music], [Applause], etc.
    text = re.sub(r"\[(.*?)\]", "", text)

    # Normalize whitespace
    text = re.sub(r"\s+", " ", text).strip()

    # Deduplicate overlapping ASR sentences
    sentences = []
    seen = set()
    for s in re.split(r"(?<=[.!?])\s+", text):
        key = s.lower().strip()
        if key and key not in seen:
            seen.add(key)
            sentences.append(s.strip())

    return " ".join(sentences)


def extract_clean_text(vtt_path: str) -> str:
    """
    Reads a .vtt file and extracts only the spoken text.
    """
    lines = []
    with open(vtt_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("WEBVTT") or "-->" in line or line.isdigit():
                continue
            lines.append(line)
    raw_text = " ".join(lines)
    return clean_youtube_caption(raw_text)


# ---------- TRANSCRIPT FETCHER ----------
def fetch_transcript(video_id: str) -> dict:
    """
    Downloads and cleans transcript of a video using yt-dlp.
    Returns dictionary with video_id and clean text.
    """
    tmp_dir = tempfile.mkdtemp()
    output_template = os.path.join(tmp_dir, "%(id)s")
    url = f"https://www.youtube.com/watch?v={video_id}"

    cmd = [
        "yt-dlp",
        "--write-auto-sub",
        "--write-sub",
        "--sub-lang", "en",
        "--sub-format", "vtt",
        "--skip-download",
        "--user-agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "--geo-bypass",
        "-o", output_template,
        url
    ]

    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        vtt_files = glob.glob(os.path.join(tmp_dir, "*.vtt"))
        if not vtt_files:
            # Return None to indicate no transcript available
            return None

        text = extract_clean_text(vtt_files[0])
        return {"video_id": video_id, "text": text if text else None}

    except Exception:
        return None  # Return None on any error

    finally:
        for f in glob.glob(os.path.join(tmp_dir, "*")):
            try:
                os.remove(f)
            except:
                pass
        try:
            os.rmdir(tmp_dir)
        except:
            pass


# ---------- API ENDPOINT ----------
@app.route("/transcripts", methods=["POST"])
def get_transcripts():
    data = request.get_json(silent=True)
    if not data or "video_ids" not in data:
        return jsonify({"error": "Request must contain JSON with a 'video_ids' array"}), 400

    video_ids = data["video_ids"]
    results = []

    with Pool(processes=MAX_PROCESSES) as pool:
        async_results = [pool.apply_async(fetch_transcript, (vid,)) for vid in video_ids]

        for async_res in async_results:
            try:
                result = async_res.get(timeout=TIMEOUT_PER_VIDEO)
                if result:  # Only append if transcript exists
                    results.append(result)
            except TimeoutError:
                # Skip this video entirely
                continue

    return jsonify({"count": len(results), "results": results})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)

