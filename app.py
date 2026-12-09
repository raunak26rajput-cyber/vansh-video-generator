import os
import time

import requests
from flask import Flask, jsonify, render_template, request

app = Flask(__name__, template_folder=".")

AGNES_BASE = "https://apihub.agnes-ai.com"
AGNES_KEY = os.environ.get("AGNES_API_KEY", "")
MODEL = "agnes-video-2.5-flash"

ALLOWED_RATIOS = {"21:9", "16:9", "4:3", "1:1", "3:4", "9:16"}
ALLOWED_MODES = {"text", "keyframe", "reference"}


def agnes_headers():
    return {
        "Authorization": f"Bearer {AGNES_KEY}",
        "Content-Type": "application/json",
    }


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/ping")
def ping():
    return "ok", 200


@app.route("/api/health")
def health():
    return jsonify({"ok": True, "key_set": bool(AGNES_KEY), "model": MODEL})


@app.route("/api/generate", methods=["POST"])
def generate():
    if not AGNES_KEY:
        return jsonify({"error": "Server par API key set nahi hai (AGNES_API_KEY)."}), 500

    body = request.get_json(force=True, silent=True) or {}
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        return jsonify({"error": "Prompt khali hai."}), 400

    mode = body.get("mode") or "text"
    if mode not in ALLOWED_MODES:
        mode = "text"

    ratio = body.get("aspect_ratio") or "16:9"
    if ratio not in ALLOWED_RATIOS:
        ratio = "16:9"

    try:
        seconds = int(body.get("seconds") or 5)
    except (TypeError, ValueError):
        seconds = 5
    seconds = max(4, min(12, seconds))

    payload = {
        "model": MODEL,
        "prompt": prompt,
        "mode": mode,
        "seconds": str(seconds),
        "size": "720P",
        "aspect_ratio": ratio,
    }

    seed = body.get("seed")
    if seed not in (None, ""):
        try:
            payload["seed"] = int(seed)
        except (TypeError, ValueError):
            pass

    if mode == "keyframe":
        if body.get("first_frame"):
            payload["first_frame"] = str(body["first_frame"]).strip()
        if body.get("last_frame"):
            payload["last_frame"] = str(body["last_frame"]).strip()
        if "first_frame" not in payload and "last_frame" not in payload:
            return jsonify({"error": "Keyframe mode ke liye first ya last frame image URL chahiye."}), 400
    elif mode == "reference":
        images = body.get("images") or []
        images = [str(u).strip() for u in images if str(u).strip()][:5]
        if not images:
            return jsonify({"error": "Reference mode ke liye kam se kam 1 image URL chahiye."}), 400
        payload["images"] = images

    last_err = None
    for attempt in range(3):
        try:
            resp = requests.post(
                f"{AGNES_BASE}/v1/videos",
                headers=agnes_headers(),
                json=payload,
                timeout=60,
            )
        except requests.RequestException as e:
            last_err = f"Network error: {e}"
            time.sleep(3)
            continue

        if resp.status_code == 503:
            try:
                code = resp.json().get("code", "")
            except ValueError:
                code = ""
            if code == "video_queue_full" and attempt < 2:
                time.sleep(6)
                continue
            return jsonify({"error": "Agnes ki video queue abhi full hai — 1-2 minute baad dobara try karo."}), 503

        if resp.status_code >= 400:
            return jsonify({"error": f"Agnes API error ({resp.status_code}): {resp.text[:300]}"}), 502

        data = resp.json()
        video_id = data.get("video_id") or data.get("task_id") or data.get("id")
        if not video_id:
            return jsonify({"error": f"video_id nahi mila: {str(data)[:300]}"}), 502
        return jsonify({"video_id": video_id, "status": data.get("status", "queued")})

    return jsonify({"error": f"Submit nahi ho paya: {last_err}"}), 502


@app.route("/api/status/<video_id>")
def status(video_id):
    if not AGNES_KEY:
        return jsonify({"error": "Server par API key set nahi hai (AGNES_API_KEY)."}), 500
    try:
        resp = requests.get(
            f"{AGNES_BASE}/agnesapi",
            headers=agnes_headers(),
            params={"video_id": video_id, "model_name": MODEL},
            timeout=60,
        )
    except requests.RequestException as e:
        return jsonify({"error": f"Network error: {e}"}), 502
    if resp.status_code >= 400:
        return jsonify({"error": f"Agnes API error ({resp.status_code}): {resp.text[:300]}"}), 502
    data = resp.json()
    out = {"status": data.get("status", "unknown")}
    url = data.get("url") or data.get("video_url")
    if url:
        out["url"] = url
    if data.get("error"):
        out["error"] = data["error"]
    return jsonify(out)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
