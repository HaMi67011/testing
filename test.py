from flask import Flask, request, jsonify
from concurrent.futures import ThreadPoolExecutor, as_completed
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    TranscriptsDisabled,
    NoTranscriptFound,
    VideoUnavailable
)
import requests

app = Flask(__name__)

MAX_WORKERS = 5
TIMEOUT_PER_VIDEO = 20


def check_youtube_access(video_id):
    """
    Simple check if Render server can access YouTube.
    Returns HTTP status code and reason.
    """
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        resp = requests.get(url, timeout=5)
        return {"video_id": video_id, "status_code": resp.status_code, "reason": resp.reason}
    except Exception as e:
        return {"video_id": video_id, "status_code": None, "reason": str(e)}


def fetch_transcript(video_id):
    try:
        transcript = YouTubeTranscriptApi().fetch(video_id)
        full_text = " ".join([s.text for s in transcript.snippets])
        return {"video_id": video_id, "text": full_text}

    except (TranscriptsDisabled, NoTranscriptFound, VideoUnavailable):
        return {"video_id": video_id, "text": ""}

    except Exception as e:
        return {"video_id": video_id, "text": "", "error": str(e)}


@app.route("/transcripts", methods=["POST"])
def get_transcripts():
    data = request.get_json(silent=True)

    if not data or "video_ids" not in data:
        return jsonify({"error": "Request must contain JSON with a 'video_ids' array"}), 400

    video_ids = data["video_ids"]
    results = []
    access_checks = []

    # Use threads for safety on Render
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        # 1️⃣ Submit transcript fetch jobs
        future_to_vid = {executor.submit(fetch_transcript, vid): vid for vid in video_ids}
        for future in as_completed(future_to_vid, timeout=TIMEOUT_PER_VIDEO):
            vid = future_to_vid[future]
            try:
                results.append(future.result())
            except Exception:
                results.append({"video_id": vid, "text": ""})

        # 2️⃣ Submit YouTube access checks
        future_to_vid2 = {executor.submit(check_youtube_access, vid): vid for vid in video_ids}
        for future in as_completed(future_to_vid2):
            access_checks.append(future.result())

    return jsonify({
        "count": len(results),
        "results": results,
        "youtube_access": access_checks
    })


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, threaded=True, debug=True)

