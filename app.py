import os
import time
import random
import re
import json
import requests
import numpy as np
from datetime import datetime

from yt_dlp import YoutubeDL
import whisper
from moviepy.editor import *
from PIL import Image, ImageDraw, ImageFont
from googleapiclient.http import MediaFileUpload
from youtube_client import get_youtube_service
import librosa

# ==============================
# 🔑 API KEYS
# ==============================
YOUTUBE_API_KEY = "AIzaSyCaxaS4iFHRAGhyIicOZ00MNE4P4eeMh8E"
GEMINI_API_KEY  = "AIzaSyBF6rcEWU4_fa2BvwNx_WsOAo-HyLD0KAE"
SEEN_FILE       = "seen_videos.json"

# ==============================
# 🎯 THRESHOLDS
# ==============================
MIN_VIEWS        = 500_000     # Minimum view count to consider a video
MIN_VIEWS_SEARCH = 200_000     # Lower bar for search-based results
MAX_DURATION     = 600         # Max video length in seconds
MIN_DURATION     = 15

# ==============================
# 🔧 HELPERS
# ==============================
def load_seen():
    if not os.path.exists(SEEN_FILE):
        return set()
    try:
        with open(SEEN_FILE, "r") as f:
            return set(json.load(f))
    except:
        return set()

def save_seen(seen):
    trimmed = list(seen)[-500:]
    with open(SEEN_FILE, "w") as f:
        json.dump(trimmed, f, indent=2)

def find_downloaded_video():
    for ext in ["mp4", "webm", "mkv", "avi", "mov"]:
        if os.path.exists(f"video.{ext}"):
            return f"video.{ext}"
    return None

def format_views(n):
    if n >= 1_000_000:
        return f"{n/1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n/1_000:.0f}K"
    return str(n)

# ==============================
# 📈 GET VIDEO STATS (views, likes)
# ==============================
def get_video_stats(video_ids: list) -> dict:
    """Batch-fetch view counts for up to 50 video IDs at once."""
    if not video_ids:
        return {}
    try:
        params = {
            "part": "statistics,contentDetails,snippet",
            "id": ",".join(video_ids[:50]),
            "key": YOUTUBE_API_KEY,
        }
        res = requests.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params=params,
            timeout=10,
        ).json()
        stats = {}
        for item in res.get("items", []):
            vid_id = item["id"]
            s = item.get("statistics", {})
            cd = item.get("contentDetails", {})
            sn = item.get("snippet", {})

            # parse ISO 8601 duration → seconds
            dur_raw = cd.get("duration", "PT0S")
            dur_sec = _parse_iso_duration(dur_raw)

            stats[vid_id] = {
                "views":    int(s.get("viewCount", 0)),
                "likes":    int(s.get("likeCount", 0)),
                "comments": int(s.get("commentCount", 0)),
                "duration": dur_sec,
                "title":    sn.get("title", ""),
                "is_live":  sn.get("liveBroadcastContent") == "live",
            }
        return stats
    except Exception as e:
        print(f"   ⚠️ Stats fetch failed: {e}")
        return {}

def _parse_iso_duration(s):
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s)
    if not m:
        return 0
    h, mn, sec = (int(x or 0) for x in m.groups())
    return h * 3600 + mn * 60 + sec

def is_video_suitable(stat: dict, min_views=MIN_VIEWS) -> bool:
    if not stat:
        return False
    if stat.get("is_live"):
        return False
    dur = stat.get("duration", 0)
    if dur < MIN_DURATION or dur > MAX_DURATION:
        return False
    if stat.get("views", 0) < min_views:
        return False
    return True

# ==============================
# 🌐 STRATEGY 0: GOOGLE TRENDS
# ==============================
def fetch_google_trends_topics() -> list:
    """Scrape Google Trends RSS for currently trending search topics."""
    print("🌍 Fetching Google Trends...")
    topics = []
    regions = ["US", "GB", "EG", "GLOBAL"]
    for geo in regions:
        try:
            url = f"https://trends.google.com/trending/rss?geo={geo}"
            res = requests.get(url, timeout=10,
                               headers={"User-Agent": "Mozilla/5.0"})
            items = re.findall(r"<item>.*?</item>", res.text, re.DOTALL)
            for item in items[:10]:
                title_m = re.search(
                    r"<title><!\[CDATA\[(.+?)\]\]></title>|<title>(.+?)</title>",
                    item
                )
                if title_m:
                    t = title_m.group(1) or title_m.group(2)
                    if t and len(t) > 2:
                        topics.append(t.strip())
        except Exception as e:
            print(f"   ⚠️ Trends {geo}: {e}")
    topics = list(dict.fromkeys(topics))  # deduplicate preserving order
    print(f"   ✅ Got {len(topics)} trending topics: {topics[:5]}")
    return topics

# ==============================
# 🔥 STRATEGY 1: DIRECT TRENDING (with view filter)
# ==============================
YOUTUBE_CATEGORY_IDS = ["1", "10", "17", "20", "22", "23", "24", "25", "28"]
REGION_CODES = ["US", "GB", "CA", "AU", "IN", "BR"]

def fetch_trending_videos(seen):
    print("📈 Strategy 1: Direct trending (high-view filter)...")
    candidates = []

    for cat_id in random.sample(YOUTUBE_CATEGORY_IDS, k=5):
        for region in random.sample(REGION_CODES, k=2):
            try:
                params = {
                    "part": "id",
                    "chart": "mostPopular",
                    "maxResults": 50,
                    "regionCode": region,
                    "videoCategoryId": cat_id,
                    "key": YOUTUBE_API_KEY,
                }
                res = requests.get(
                    "https://www.googleapis.com/youtube/v3/videos",
                    params=params, timeout=10
                ).json()
                for item in res.get("items", []):
                    vid_id = item["id"]
                    if vid_id not in seen:
                        candidates.append(vid_id)
            except:
                continue

    if not candidates:
        return None, None

    candidates = list(dict.fromkeys(candidates))
    print(f"   Found {len(candidates)} candidates → checking stats...")

    scored = []
    for i in range(0, min(len(candidates), 150), 50):
        batch = candidates[i:i+50]
        stats = get_video_stats(batch)
        for vid_id, stat in stats.items():
            if is_video_suitable(stat, min_views=MIN_VIEWS):
                scored.append((vid_id, stat))

    if not scored:
        print("   ⚠️ No trending videos passed view threshold")
        return None, None

    # Sort by views descending, pick from top 5 randomly for variety
    scored.sort(key=lambda x: x[1]["views"], reverse=True)
    pick_id, pick_stat = random.choice(scored[:5])
    print(f"   ✅ Trending: {pick_id} | 👁 {format_views(pick_stat['views'])} | \"{pick_stat['title'][:50]}\"")
    return pick_id, pick_stat

# ==============================
# 🔥 STRATEGY 2: TRENDING TOPICS SEARCH
# ==============================
def fetch_trends_search_video(seen, trends: list = None):
    print("🔍 Strategy 2: Trending-topic search...")
    if not trends:
        trends = fetch_google_trends_topics()

    if not trends:
        trends = ["viral 2025", "shocking moment", "amazing video 2025"]

    queries = trends[:8] + [f"{t} video" for t in trends[:4]]
    random.shuffle(queries)

    opts = {
        "quiet": True, "extract_flat": True,
        "skip_download": True, "ignoreerrors": True,
        "socket_timeout": 15,
    }

    for query in queries:
        try:
            print(f"   Searching: '{query}'")
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"ytsearch15:{query}", download=False)
                entries = [
                    e for e in (info.get("entries", []) if info else [])
                    if e and len(e.get("id", "")) == 11
                ]
                if not entries:
                    continue

                batch_ids = [e["id"] for e in entries if e["id"] not in seen]
                if not batch_ids:
                    continue

                stats = get_video_stats(batch_ids)
                valid = [
                    (vid_id, stat) for vid_id, stat in stats.items()
                    if is_video_suitable(stat, min_views=MIN_VIEWS_SEARCH)
                ]
                if not valid:
                    continue

                valid.sort(key=lambda x: x[1]["views"], reverse=True)
                pick_id, pick_stat = valid[0]
                print(f"   ✅ Found: {pick_id} | 👁 {format_views(pick_stat['views'])} | \"{pick_stat['title'][:50]}\"")
                return pick_id, pick_stat

        except Exception as e:
            print(f"   ⚠️ Search error: {e}")
            continue

    return None, None

# ==============================
# 🔥 STRATEGY 3: YOUTUBE API SEARCH (view-sorted)
# ==============================
SEARCH_CATEGORIES = [
    "viral video 2025", "shocking moment caught on camera",
    "unbelievable reaction", "insane sports moment 2025",
    "nba best plays", "football amazing goals 2025",
    "wild animal encounter", "mind blowing experiment",
    "world record broken 2025", "street performance viral",
    "amazing talent show", "unexpected plot twist",
    "gaming world record", "epic fail compilation",
]

def fetch_api_search_video(seen):
    print("🎯 Strategy 3: YouTube API search (view-sorted)...")
    query = random.choice(SEARCH_CATEGORIES)
    try:
        params = {
            "part": "id",
            "q": query,
            "type": "video",
            "order": "viewCount",           # ← sort by views
            "maxResults": 25,
            "relevanceLanguage": "en",
            "key": YOUTUBE_API_KEY,
        }
        res = requests.get(
            "https://www.googleapis.com/youtube/v3/search",
            params=params, timeout=10
        ).json()
        ids = [
            item["id"]["videoId"]
            for item in res.get("items", [])
            if item["id"].get("videoId") and item["id"]["videoId"] not in seen
        ]
        if not ids:
            return None, None

        stats = get_video_stats(ids)
        valid = [
            (vid_id, stat) for vid_id, stat in stats.items()
            if is_video_suitable(stat, min_views=MIN_VIEWS_SEARCH)
        ]
        if not valid:
            return None, None

        valid.sort(key=lambda x: x[1]["views"], reverse=True)
        pick_id, pick_stat = random.choice(valid[:3])
        print(f"   ✅ API search: {pick_id} | 👁 {format_views(pick_stat['views'])} | \"{pick_stat['title'][:50]}\"")
        return pick_id, pick_stat

    except Exception as e:
        print(f"   ⚠️ API search error: {e}")
        return None, None

# ==============================
# 🎬 MAIN VIDEO PICKER
# ==============================
def get_best_video(trends: list = None):
    seen = load_seen()
    print(f"🧠 Seen videos: {len(seen)}")

    strategies = [
        lambda s: fetch_trending_videos(s),
        lambda s: fetch_trends_search_video(s, trends),
        lambda s: fetch_api_search_video(s),
    ]

    if random.random() < 0.3:
        random.shuffle(strategies)

    for strategy in strategies:
        try:
            vid_id, stat = strategy(seen)
            if vid_id:
                seen.add(vid_id)
                save_seen(seen)
                return f"https://www.youtube.com/watch?v={vid_id}", vid_id, stat
        except Exception as e:
            print(f"⚠️ Strategy failed: {e}")

    # Fallback — well-known viral videos
    print("⚠️ All strategies failed → fallback")
    fallbacks = ["dQw4w9WgXcQ", "3JZ_D3ELwOQ", "9bZkp7q19f0", "Zi_XLOBDo_Y"]
    for vid_id in fallbacks:
        if vid_id not in seen:
            seen.add(vid_id)
            save_seen(seen)
            return f"https://www.youtube.com/watch?v={vid_id}", vid_id, None
    vid_id = random.choice(fallbacks)
    return f"https://www.youtube.com/watch?v={vid_id}", vid_id, None

# ==============================
# 1. DOWNLOAD
# ==============================

# yt-dlp format attempts — tried in order until one produces a real file
_DOWNLOAD_ATTEMPTS = [
    # Attempt 1 — best mp4+m4a, tv_embedded client (bypasses n-challenge on most videos)
    {
        "format": "bv*[ext=mp4]+ba[ext=m4a]/best[ext=mp4]/best",
        "extractor_args": {"youtube": {"player_client": ["tv_embedded", "mweb"]}},
    },
    # Attempt 2 — any format, ios client
    {
        "format": "best[ext=mp4]/best",
        "extractor_args": {"youtube": {"player_client": ["ios"]}},
    },
    # Attempt 3 — plain best, no client hint
    {
        "format": "best",
        "extractor_args": {},
    },
]

def _try_download(url: str) -> bool:
    """Try downloading url with multiple yt-dlp configs. Returns True if a video file appeared."""
    base_opts = {
        "outtmpl":          "video.%(ext)s",
        "noplaylist":       True,
        "ignoreerrors":     True,
        "no_cache_dir":     True,
        "sleep_interval":   1,
        "max_sleep_interval": 3,
        "http_headers": {
            "User-Agent":      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        },
    }
    for i, attempt in enumerate(_DOWNLOAD_ATTEMPTS, 1):
        print(f"   ⬇️  Download attempt {i}/{len(_DOWNLOAD_ATTEMPTS)}...")
        opts = {**base_opts, **attempt}
        try:
            with YoutubeDL(opts) as ydl:
                ydl.download([url])
        except Exception as e:
            print(f"   ⚠️  yt-dlp error: {e}")

        path = find_downloaded_video()
        if path and os.path.getsize(path) > 100_000:   # must be > 100 KB
            print(f"   ✅ Downloaded: {path}  ({os.path.getsize(path)//1024} KB)")
            return True

        # Clean stale/empty file before next attempt
        for ext in ["mp4","webm","mkv","avi","mov"]:
            f = f"video.{ext}"
            if os.path.exists(f):
                os.remove(f)

    return False


def download_video(trends: list = None):
    # Clean old files
    for ext in ["mp4", "webm", "mkv", "avi", "mov"]:
        if os.path.exists(f"video.{ext}"):
            os.remove(f"video.{ext}")

    # We allow up to 5 different video picks before giving up
    seen_this_run = set()
    for attempt_n in range(5):
        url, video_id, stat = get_best_video(trends)

        # Avoid retrying the same video in one run
        if video_id in seen_this_run:
            continue
        seen_this_run.add(video_id)

        print(f"⬇️  [{attempt_n+1}] Downloading: {url}")
        success = _try_download(url)

        if not success:
            print(f"   ❌ Download failed for {video_id} — trying next video...")
            # Remove from seen so the picker doesn't exclude it permanently
            # (it was already added inside get_best_video, leave it — avoid re-download loops)
            continue

        # Convert non-mp4 to mp4
        video_path = find_downloaded_video()
        if video_path and video_path != "video.mp4":
            print(f"🔄 Converting {video_path} → video.mp4")
            clip = VideoFileClip(video_path)
            clip.write_videofile("video.mp4", codec="libx264", audio_codec="aac", logger=None)
            clip.close()
            os.remove(video_path)

        # Final sanity check
        if not os.path.exists("video.mp4") or os.path.getsize("video.mp4") < 100_000:
            print("   ❌ video.mp4 missing or too small after conversion — retrying...")
            continue

        print(f"✅ video.mp4 ready  ({os.path.getsize('video.mp4')//1024} KB)")
        return url, video_id, stat

    raise RuntimeError("❌ Failed to download a valid video after 5 attempts.")

# ==============================
# 🔊 AUDIO SAFETY
# ==============================
def detect_music_in_clip(video_clip):
    try:
        audio_path = "temp_audio.wav"
        video_clip.audio.write_audiofile(audio_path, verbose=False, logger=None)
        y, sr = librosa.load(audio_path)
        flatness = np.mean(librosa.feature.spectral_flatness(y=y))
        return flatness > 0.25
    except:
        return False

def process_audio_safely(video_clip):
    try:
        if not detect_music_in_clip(video_clip):
            return video_clip
        print("🎵 Music detected → lowering audio")
        lowered = video_clip.audio.volumex(0.25)
        if os.path.exists("safe_music.mp3"):
            bg = AudioFileClip("safe_music.mp3").subclip(0, video_clip.duration).volumex(0.4)
            return video_clip.set_audio(CompositeAudioClip([lowered, bg]))
        return video_clip.set_audio(lowered)
    except:
        return video_clip

# ==============================
# 2. TRANSCRIBE
# ==============================
def transcribe():
    if not os.path.exists("video.mp4") or os.path.getsize("video.mp4") < 100_000:
        raise FileNotFoundError("video.mp4 missing or too small — download failed")
    print("🎙️  Transcribing...")
    model = whisper.load_model("base")
    return model.transcribe("video.mp4")

# ==============================
# 3. COMMENT TIMESTAMPS
# ==============================
def extract_timestamp_comments(video_id):
    try:
        params = {
            "part": "snippet",
            "videoId": video_id,
            "maxResults": 100,
            "order": "relevance",
            "textFormat": "plainText",
            "key": YOUTUBE_API_KEY,
        }
        res = requests.get(
            "https://www.googleapis.com/youtube/v3/commentThreads",
            params=params, timeout=10
        ).json()
        timestamps = []
        for item in res.get("items", []):
            text = item["snippet"]["topLevelComment"]["snippet"]["textDisplay"]
            for m in re.findall(r"(\d{1,2}:\d{2}(?::\d{2})?)", text):
                parts = list(map(int, m.split(":")))
                sec = (parts[0] * 3600 + parts[1] * 60 + parts[2]
                       if len(parts) == 3 else parts[0] * 60 + parts[1])
                timestamps.append(sec)
        return timestamps
    except:
        return []

# ==============================
# 4. SMART SEGMENT SCORING
# ==============================
VIRAL_WORDS = [
    "crazy", "insane", "wait", "what", "no way", "bro", "look",
    "listen", "omg", "wow", "amazing", "unbelievable", "impossible",
    "never seen", "first time", "broke", "record", "viral", "trending",
    "shocked", "reaction", "you won't believe", "watch this",
]

def get_best_segment(transcript, video_id=None, video_duration=None):
    segments = transcript.get("segments", [])
    if not segments:
        return {"start": 0, "end": min(30, video_duration or 30)}

    max_start = (video_duration - 20) if video_duration and video_duration > 25 else None

    # Priority 1 — comment timestamps (human curation)
    if video_id:
        ts = extract_timestamp_comments(video_id)
        # Filter out timestamps beyond actual video duration
        if video_duration:
            ts = [t for t in ts if t < video_duration - 5]
        if ts:
            from collections import Counter
            rounded = [round(t / 5) * 5 for t in ts]
            best_ts = Counter(rounded).most_common(1)[0][0]
            start = max(0, best_ts - 2)
            if max_start is not None:
                start = min(start, max_start)
            end = min(start + 45, video_duration or start + 45)
            print(f"🔥 Using comment-cited timestamp: {start}s")
            return {"start": start, "end": end}

    # Priority 2 — NLP scoring over transcript windows
    best_score, best_range = 0, (0, min(45, segments[-1]["end"]))
    for i, seg_i in enumerate(segments):
        start = seg_i["start"]
        window_text = []
        for j in range(i, len(segments)):
            seg_j = segments[j]
            dur = seg_j["end"] - start
            if dur < 25:
                window_text.append(seg_j["text"])
                continue
            if dur > 50:
                break
            window_text.append(seg_j["text"])
            text = " ".join(window_text).lower()
            score = (
                sum(w in text for w in VIRAL_WORDS) * 5 +
                text.count("!") * 3 +
                text.count("?") * 2 +
                len(text.split()) / 8
            )
            if score > best_score:
                best_score = score
                best_range = (start, seg_j["end"])

    print(f"🎬 Best segment: {best_range[0]:.1f}s → {best_range[1]:.1f}s  (score={best_score:.1f})")
    return {"start": best_range[0], "end": best_range[1]}

# ==============================
# 5. VIDEO PROCESSING
# ==============================
def get_font(size=100):
    for path in [
        "BebasNeue.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]:
        try:
            return ImageFont.truetype(path, size)
        except:
            continue
    return ImageFont.load_default()

def draw_caption_bar(clip, text: str, position: str = "top"):
    """Render a semi-transparent caption bar with bold white text."""
    W, H = 1080, 1920
    bar_h = 160
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    bar_y = 80 if position == "top" else H - bar_h - 80
    draw.rectangle([(0, bar_y), (W, bar_y + bar_h)], fill=(0, 0, 0, 180))

    font = get_font(72)
    words = text.split()
    lines, line = [], []
    for w in words:
        test = " ".join(line + [w])
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] > W - 60:
            if line:
                lines.append(" ".join(line))
            line = [w]
        else:
            line.append(w)
    if line:
        lines.append(" ".join(line))

    y_text = bar_y + (bar_h - len(lines) * 80) // 2
    for ln in lines:
        bbox = draw.textbbox((0, 0), ln, font=font)
        x = (W - (bbox[2] - bbox[0])) // 2
        draw.text((x + 3, y_text + 3), ln, font=font, fill=(0, 0, 0, 200))
        draw.text((x, y_text), ln, font=font, fill="white")
        y_text += 82

    return ImageClip(np.array(img)).set_duration(clip.duration)

def create_final_video(segment, video_title: str = ""):
    video = VideoFileClip("video.mp4")
    dur = video.duration
    # Clamp segment safely inside actual video duration
    start = max(0, min(segment["start"] - 1, dur - 20))
    end   = min(dur, max(segment["end"] + 1, start + 20))
    print(f"✂️  Cutting {start:.1f}s → {end:.1f}s  (video={dur:.1f}s)")
    clip = video.subclip(start, end)
    clip = process_audio_safely(clip)

    if clip.duration < 20:
        print("⚠️ Clip too short → expanding")
        start = max(0, start - 10)
        end = min(video.duration, end + 10)
        clip = video.subclip(start, end)

    # ── Portrait crop / letterbox ──
    clip = clip.resize(width=1080)
    if clip.h < 1920:
        import cv2
        bg = clip.resize(height=1920).fl_image(
            lambda f: cv2.GaussianBlur(f, (51, 51), 0)
        )
        fg = clip.resize(width=1080).set_position("center")
        clip = CompositeVideoClip([bg.set_opacity(0.65), fg], size=(1080, 1920))
    else:
        clip = clip.crop(
            x_center=clip.w / 2, y_center=clip.h / 2,
            width=1080, height=1920
        )

    # ── Overlay hook text ──
    layers = [clip]
    if video_title:
        caption = draw_caption_bar(clip, video_title[:80], position="top")
        layers.append(caption)

    CompositeVideoClip(layers).write_videofile(
        "final.mp4", fps=30, codec="libx264", audio_codec="aac"
    )
    video.close()

# ==============================
# 6. AI METADATA  (hook-optimised)
# ==============================
def generate_metadata(transcript_text: str, original_title: str = "", views: int = 0, trends: list = None):

    # ── Build rich context from all available signals ──
    context_parts = []
    if original_title:
        context_parts.append(f"Original video title: \"{original_title}\"")
    if views:
        context_parts.append(f"Original video views: {format_views(views)} (already viral)")
    if trends:
        context_parts.append(f"What people are searching RIGHT NOW: {', '.join(trends[:8])}")
    context = "\n".join(context_parts)

    prompt = f"""You are the top YouTube Shorts strategist — your titles average 40% CTR.

=== VIDEO CONTEXT ===
{context}

=== TRANSCRIPT (what is actually said/happening) ===
{transcript_text[:600]}

=== YOUR TASK ===
Analyze the transcript carefully. Identify:
1. The most surprising, emotional, or shocking MOMENT in this specific video
2. Who the subject is (person, animal, athlete, etc.)
3. What the core action or twist is

Then create metadata that is 100% specific to THIS video — never generic.

Return ONLY this JSON (no markdown, no extra text):
{{
  "title": "...",
  "hook_title": "...",
  "description": "...",
  "tags": ["tag1", "tag2", ...]
}}

=== STRICT RULES ===

TITLE (under 60 chars):
- Must reference what ACTUALLY happens in this specific video
- Use one of these proven formulas, filled with video-specific details:
  * "[Specific person/subject] did [specific shocking thing]... 😱"
  * "Nobody expected [specific twist from video] 👀"
  * "The moment [specific person] [specific action] #shorts"
  * "POV: [specific relatable scenario from video]"
  * "Wait for what [subject] does at the end... 🤯"
  * "How did [subject] [specific achievement]?!"
- BANNED generic titles: "Nobody Expected This", "You Won't Believe", "Watch Till End", "Amazing Video"
- MUST contain at least one specific noun from the video (sport, animal, name, place, object)
- Add 1-2 relevant emojis at the end

HOOK_TITLE (shown as overlay text ON the video, 4-7 words, ALL CAPS, no emoji):
- Summarize the KEY moment in the video in 4-7 ALL CAPS words
- Must create urgency or shock: "HE ACTUALLY DID IT", "WATCH WHAT HAPPENS NEXT", "THEY DIDNT SEE IT COMING"
- Be specific to video content, never generic

DESCRIPTION (3 sentences max):
- Sentence 1: Ask a question or make a shocking claim about what happens IN THIS VIDEO
- Sentence 2: Tease what viewers will feel watching it
- Sentence 3: Call to action + 15-20 hashtags (mix niche topic tags + #shorts #viral #fyp #trending)

TAGS: 20 tags — first 5 must be specific to this video's topic, rest mix niche + broad"""

    try:
        res = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={GEMINI_API_KEY}",
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.9, "maxOutputTokens": 600},
            },
            timeout=20,
        )
        rj = res.json()
        # Handle quota / safety / error responses gracefully
        if "error" in rj:
            raise ValueError(f"Gemini API error: {rj['error'].get('message','unknown')}")
        candidates = rj.get("candidates") or []
        if not candidates:
            raise ValueError(f"Gemini returned no candidates: {rj}")
        content = candidates[0]["content"]["parts"][0]["text"].strip()
        content = re.sub(r"```json|```", "", content).strip()
        # Extract JSON object even if Gemini added preamble text
        json_match = re.search(r"\{.*\}", content, re.DOTALL)
        if not json_match:
            raise ValueError("No JSON object found in Gemini response")
        return json.loads(json_match.group())

    except Exception as e:
        print(f"⚠️ Metadata fallback ({e})")
        return {
            "title": "Nobody Expected This... 😱 #shorts",
            "hook_title": "WAIT FOR THE END",
            "description": (
                "You won't believe what happened next! 👀 "
                "Watch till the end — this will blow your mind. 🤯\n"
                "#shorts #viral #trending #fyp #youtube #amazing "
                "#unbelievable #mustwatch #2025 #wow"
            ),
            "tags": [
                "shorts", "viral", "trending", "fyp", "youtube shorts",
                "funny", "amazing", "2025", "unbelievable", "mustwatch",
                "wow", "omg", "reaction", "unexpected", "crazy",
                "mindblowing", "epic", "moments", "bestof", "reels",
            ],
        }

# ==============================
# 7. UPLOAD
# ==============================
def upload(transcript, meta: dict):
    youtube = get_youtube_service()

    body = {
        "snippet": {
            "title":       meta["title"][:60],
            "description": meta["description"],
            "tags":        meta.get("tags", [])[:20],
            "categoryId":  "24",
        },
        "status": {
            "privacyStatus":          "public",
            "selfDeclaredMadeForKids": False,
        },
    }

    req = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=MediaFileUpload("final.mp4", mimetype="video/mp4"),
    )
    print("🚀 Uploading...")
    res = req.execute()
    uploaded_url = f"https://youtube.com/shorts/{res['id']}"
    print(f"✅ Uploaded: {uploaded_url}")
    print(f"   Title: {meta['title']}")
    return uploaded_url

# ==============================
# MAIN
# ==============================
def run():
    print(f"\n{'='*55}\n🕐  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n{'='*55}\n")

    # Fetch trends once — reused across download + metadata
    trends = fetch_google_trends_topics()

    url, video_id, stat = download_video(trends)
    original_title = stat["title"] if stat else ""
    views          = stat["views"] if stat else 0

    transcript = transcribe()
    # Read actual duration so segment clamping works correctly
    from moviepy.editor import VideoFileClip as _VFC
    _vc = _VFC("video.mp4"); _dur = _vc.duration; _vc.close()
    segment    = get_best_segment(transcript, video_id=video_id, video_duration=_dur)
    meta       = generate_metadata(
        transcript_text=transcript.get("text", "")[:400],
        original_title=original_title,
        views=views,
        trends=trends,
    )

    print(f"\n📝 Generated metadata:")
    print(f"   Title    : {meta['title']}")
    print(f"   Hook text: {meta.get('hook_title', '')}")
    print(f"   Tags     : {meta.get('tags', [])[:6]} ...")

    create_final_video(segment, video_title=meta.get("hook_title", ""))
    upload(transcript, meta)

def loop_run():
    cycle = 0
    while True:
        cycle += 1
        try:
            print(f"\n🚀 ═══════════════ CYCLE {cycle} ═══════════════\n")
            for f in ["video.mp4", "final.mp4", "temp_audio.wav"]:
                if os.path.exists(f):
                    os.remove(f)
            run()
            print(f"\n✅ Cycle {cycle} done!  Sleeping 1.5 hours...\n")
        except Exception as e:
            import traceback
            print(f"❌ Cycle {cycle} crashed: {e}")
            traceback.print_exc()
            print("⏳ Retry in 5 min...")
            time.sleep(300)
            continue
        time.sleep(5400)

if __name__ == "__main__":
    loop_run()