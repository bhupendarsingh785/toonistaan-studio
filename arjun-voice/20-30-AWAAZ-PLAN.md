# 20–30 alag awaazon ki training — plan

## Abhi hamare paas kya hai (gina hua)
- **Arjun ki recording**: 40 min 49 s → 1,149 clip (1 speaker, sabse saaf)
- **HINDI-REAL-VOICE.zip**: 247 clip, ~44 MB — asli Hindi bolne wale, par
  bina speaker-label aur bina transcript (bhajan/kahani/vlog mix)
- **reference-clips.zip**: 9 file (madhur + kuch) — chhote sample
- **Sound effects/music**: hazaaron file — par ye **awaaz nahi**, training me
  sirf background ke liye kaam aayengi

**Sach:** in se 20–30 speaker ka training data nahi banta. Speaker + transcript
chahiye — isliye khule (open) Hindi corpora milane padenge.

## 20–30 awaaz ke liye data (free, legal)
| Corpus | Kya milta hai | Kahan |
|---|---|---|
| **Common Voice Hindi** (Mozilla, CC0) | hazaaron speaker, har clip ka text + speaker id | commonvoice.mozilla.org / HF: `mozilla-foundation/common_voice_17_0` |
| **IndicTTS Hindi** | studio quality, multi-speaker Hindi | HF: `ai4bharat/IndicTTS` |
| **Shrutilipi** | Indian languages, long speech + text | HF: `ai4bharat/Shrutilipi` |
| **IndicSUPERB** | Hindi + aur bhashayein | HF: `ai4bharat/IndicSUPERB` |
| Hamari HINDI-REAL-VOICE | 247 clip | apni file |

## Train kaise (asli tareeka)
1. **Speaker chhaanto** — Common Voice ke `client_id` se 25–30 speaker,
   har ek ke 5–15 minute (kam se kam 2 min)
2. **Transcript jodo** — Common Voice me sentence pehle se hai
3. **Saaf karo** — 24 kHz mono, silence trim, loudness -23 LUFS
4. **Model**: XTTS-v2 multi-speaker fine-tune (Coqui recipe) ya VITS multi-speaker
   - Kaggle T4: batch 4–8, 15–25 epoch, ~3–5 ghante
5. **Test** — har speaker ki 2 line generate karke sunna, phir judge karna

## Kaggle notebook (agle kadam)
`arjun-voice-kaggle.ipynb` me data-prep cell joda ja sakta hai:
- `datasets` se Common Voice Hindi stream
- 25 speaker chhaan kar `/kaggle/working/cv25/` me wav + `metadata.csv`
- `metadata.csv` format: `file|text|speaker`

## Dhyan
- 20–30 speaker ka model **har kisi ki 100% copy nahi** karta — average
  seekhta hai. Best quality tab aati hai jab har speaker ke 10+ min hon.
- Arjun ki awaaz alag se **fine-tune** karni chahiye (uske paas 19.7 min hai).
