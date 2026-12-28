# Practice scalper (for later, back in Finland)

No wallet, no private key, no real trades. Not yet run on a real device.

## When to set it up
Only if the SCALP total on the main results page is still positive after 30 or more trades
at the +30% / -15% rules.

## What you need
- A laptop that stays on and awake (or a spare Android with Termux, or a server)
- Python 3
- Your Telegram bot token and your numeric Telegram ID

## Run it
    TOKEN=your_token ADMIN_USER_ID=your_id python3 scalper.py

Those are Mac and Linux style. Never save the token in this repository.
Test in Telegram with `/scalp <token address>`, then `/positions` and `/kill`.

## Still to do
- Add the "Scalp $1.10" button to the alerts (only after the scalper is running)
- Real trading (Jupiter, rent reclaim) is not built
