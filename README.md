# TradePilot11 v5.0 — Self-Testing Trading Bot (Telegram)

Paper-trading / signal bot for Gold, Oil, Forex, Bitcoin and Indian market (NIFTY / BANKNIFTY / stocks).

## v5.0 में क्या बदला
- **परमानेंट मेमोरी:** Render free plan हर restart पर disk मिटा देता है, इसलिए पहले ब्रेन कभी सीख नहीं पाता था। अब सारा data GitHub की `bot-data` branch में backup होता है और startup पर वापस आ जाता है।
- **Strategy Lab:** हर 6 घंटे हर strategy का हर market पर backtest (spread और fees घटाकर)।
- **शैडो टेस्ट:** हर strategy के signal का पीछे पेपर-ट्रेड चलता है।
- **ब्रेन v2:** हर market type के लिए अलग status: 🧪 टेस्टिंग → 🟢 चालू → 🔥 टॉप; लगातार 3 loss पर 🧊 24 घंटे cooldown; नुकसान वाली strategy 🔴 बंद।
- **असली alert:** सिर्फ़ तब, जब 2+ proven strategies (या 1 🔥) एक दिशा में हों, 1H trend उल्टा न हो और risk के नियम ठीक हों।
- **Source टैग:** हर trade पर लिखा होता है कि वह कहाँ से आया: 🤖 ऑटो रडार / ⏰ सेशन / 👆 आपकी कमांड / 📏 ब्रेकआउट / 📰 न्यूज़। साथ में trade ID भी।
- **Risk manager:** daily loss limit (-3R), लगातार 3 loss पर 6 घंटे का break, max 3 खुले trades, एक जैसे markets में डबल trade नहीं।
- **सही result checking:** अब result candle के high/low से जाँचा जाता है, सिर्फ़ last price से नहीं।
- नई strategies: RSI-2 Pullback, EMA 9/21 Cross, VWAP Reclaim, India ORB। Supertrend का calculation भी ठीक किया।

## Env variables (Render)
| नाम | काम |
|---|---|
| `TELEGRAM_BOT_TOKEN` | bot token |
| `TELEGRAM_CHAT_ID` | आपका chat id (alerts के लिए ज़रूरी; ZIP update सिर्फ़ इसी ID से होता है) |
| `GITHUB_TOKEN` | ZIP auto-update **और** data backup (Contents: read/write) |
| `GITHUB_REPO` | default `laxmandan2489-blip/tradepilot11` |
| `DATA_BRANCH` | default `bot-data` |

## Telegram commands
`/report` `/strategies` `/trades` `/risk` `/lab` (`/lab run`) `/trade` `/scalp` `/daily` `/news` `/macro` `/live` `/budget` `/riskpct` `/add` `/remove` `/watchlist` `/export` `/demo` `/help`

⚠️ यह कोई financial advice नहीं है। पहले paper trading करें।
