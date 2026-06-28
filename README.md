# 🎬 POV AI Reels — Automated YouTube Shorts Bot

> **Fully autonomous pipeline** that discovers trending YouTube videos, clips the best moment, adds a viral hook overlay, and publishes directly to your YouTube Shorts channel — all on autopilot.

---

## 🚀 What It Does

POV AI Reels is an end-to-end automation bot that runs continuously and does the following on each cycle:

1. **Fetches Trending Content** — Monitors Google Trends RSS feeds and YouTube most-popular charts across multiple regions and categories to find viral-worthy videos.
2. **Downloads the Best Video** — Uses `yt-dlp` with multiple fallback strategies to reliably download the selected video.
3. **Transcribes with AI** — Runs OpenAI Whisper (`base` model) to get a full transcript of the video.
4. **Finds the Best Clip** — Scores every segment using NLP (viral keyword matching, punctuation intensity) and crowd-sourced YouTube comment timestamps to pinpoint the most engaging moment.
5. **Produces a Portrait Short** — Crops/letterboxes the clip to 1080x1920 (YouTube Shorts format), adds a blurred background, and burns in an AI-generated hook text overlay using Bebas Neue font.
6. **Generates Viral Metadata** — Calls Google Gemini 1.5 Flash to write a click-optimised title, hook text, description, and 20 tags tailored to the specific video content.
7. **Uploads to YouTube** — Publishes the finished Short as public using the YouTube Data API v3 with OAuth2 authentication.
8. **Loops Every 1.5 Hours** — Runs indefinitely; on crash it retries after 5 minutes.

---

## 📁 Project Structure

```
pov_ai_reels/
├── app.py                  # Main pipeline (all core logic)
├── youtube_client.py       # YouTube OAuth2 authentication helper
├── requirements.txt        # Python dependencies
├── client_secret.json      # Google OAuth2 credentials (DO NOT COMMIT)
├── token.pickle            # Saved OAuth2 token (auto-generated)
├── seen_videos.json        # Tracks already-processed video IDs
├── BebasNeue.ttf           # Font used for caption overlays
├── video.mp4               # Temporary: downloaded source video
├── final.mp4               # Temporary: processed output Short
└── temp_audio.wav          # Temporary: audio extraction for music detection
```

---

## ⚙️ How It Works — Pipeline Detail

### 🔍 Video Discovery (3 Strategies)

The bot tries three strategies in order (occasionally shuffled for variety):

| Strategy | Method | Min Views |
|---|---|---|
| **1 – Direct Trending** | YouTube `mostPopular` chart across 9 categories x 6 regions | 500K |
| **2 – Trends Search** | Searches Google Trends topics on YouTube via `yt-dlp` | 200K |
| **3 – API Keyword Search** | YouTube Search API with 14 viral query presets, sorted by view count | 200K |

All previously processed videos are stored in `seen_videos.json` (capped at 500 entries) to avoid duplicates.

### ✂️ Clip Selection

The best 25–50 second segment is chosen by:
- **Priority 1**: Timestamps cited in top YouTube comments (crowd-sourced highlights)
- **Priority 2**: NLP scoring over sliding transcript windows — counts viral words (`crazy`, `insane`, `omg`, etc.), exclamation marks, and question marks

### 🖼️ Video Processing

- Resizes to **1080px wide**
- If shorter than 1920px tall → adds a **Gaussian-blurred background** fill at 65% opacity
- If taller → **center-crops** to 1080x1920
- Detects background music via spectral flatness (`librosa`) and lowers volume to 25% if music is present
- Burns in the AI hook text as a **semi-transparent caption bar** (top of frame)

### 🤖 AI Metadata Generation

Sends video title, view count, Google Trends topics, and transcript to **Gemini 1.5 Flash** with a strict prompt template enforcing:
- Video-specific titles (generic titles like "You Won't Believe" are banned)
- 4–7 word ALL CAPS hook text for the video overlay
- A 3-sentence description with 15–20 hashtags
- 20 tags (first 5 must be topic-specific)

---

## 🛠️ Setup & Installation

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

> **Note:** Ensure `ffmpeg` is installed and available in your system PATH.

### 2. Configure API Keys

Open `app.py` and set your keys at the top of the file:

```python
YOUTUBE_API_KEY = "YOUR_YOUTUBE_DATA_API_KEY"
GEMINI_API_KEY  = "YOUR_GOOGLE_GEMINI_API_KEY"
```

> **Security Warning**: Never commit API keys to version control. Consider using environment variables instead.

### 3. Set Up YouTube OAuth2

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a project and enable the **YouTube Data API v3**
3. Create OAuth2 credentials (Desktop app type)
4. Download the credentials and save as `client_secret.json` in the project root
5. On first run, a browser window will open for you to authorize the app — the token is saved to `token.pickle` for subsequent runs

### 4. Run the Bot

```bash
python app.py
```

The bot will start looping immediately, running a full cycle every **1.5 hours**.

---

## 📦 Dependencies

| Package | Purpose |
|---|---|
| `yt-dlp` | YouTube video downloading |
| `moviepy` | Video editing, cropping, compositing |
| `openai-whisper` | Speech-to-text transcription |
| `Pillow` | Caption bar image rendering |
| `numpy` | Array operations for video frames |
| `librosa` | Audio analysis / music detection |
| `opencv-python` | Gaussian blur for background fill |
| `google-api-python-client` | YouTube Data API v3 |
| `google-auth-oauthlib` | OAuth2 authentication flow |
| `ffmpeg-python` | FFmpeg bindings |

---

## 🎛️ Configuration

Key thresholds can be adjusted at the top of `app.py`:

```python
MIN_VIEWS        = 500_000   # Minimum views for trending strategy
MIN_VIEWS_SEARCH = 200_000   # Minimum views for search strategies
MAX_DURATION     = 600       # Max video length to consider (seconds)
MIN_DURATION     = 15        # Min video length to consider (seconds)
```

---

## ⚠️ Important Notes

- **Copyright**: Re-uploading YouTube content may violate copyright law and YouTube's Terms of Service. Use this tool responsibly and only for content you have rights to.
- **API Quotas**: The YouTube Data API has daily quota limits (10,000 units/day by default). Monitor usage in the [Google Cloud Console](https://console.cloud.google.com/).
- **Rate Limiting**: The bot sleeps 1.5 hours between cycles to reduce quota consumption.
- **Audio Safety**: If copyrighted music is detected (via spectral flatness analysis), the audio is automatically lowered to 25% volume.

---

## 📄 License

This project is for educational and personal use only.
