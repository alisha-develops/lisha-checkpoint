## lisha checkpoint (my personal slack bot)

a slackbot in my personal channel that pings me every day to write a recap, chats with me in threads, manages who's in my channels, and cleans up its own messages when i ask. it's built with python, fastapi, slack bolt, and gemini, running serverless on vercel.

| the daily nudge | the recap modal |
| :---: | :---: |
| ![daily check-in message with a recap button](https://res.cloudinary.com/rnrpiqkl/image/upload/v1797981679/how_was_your_day_msg.jpg) | ![recap modal with slack's composer](https://res.cloudinary.com/rnrpiqkl/image/upload/v1797981679/today_s_recap_modal.jpg) |

### daily check-ins

every day, the bot drops a prompt in my channel with a button. clicking it opens a modal with slack's native composer, complete with the emoji picker, formatting toolbar, and optional photo uploads. once i submit, it posts my recap to the channel, adds a `:threadparrot:` so people reply in the thread, and reacts with `:tickalisha:`, my own tick emoji.

### memory

whenever i `@` it in a channel, dm it, or reply in a thread it's already in, it reads the recent messages in that thread and feeds them straight to gemini. there's no database to set up because the slack thread *is* the memory.

![bot responding with memory](https://res.cloudinary.com/rnrpiqkl/image/upload/v1797981856/chat_with_ut.jpg)

if i want it to stop replying in an active thread, i just tell it to quiet down. it reacts with `:mute:` and stays silent until i tag it again.

![staying mute](https://res.cloudinary.com/rnrpiqkl/image/upload/v1797982751/muted_bot.jpg)

### adding & removing members

i can casually say `@lisha-checkpoint hey add @someone` or `@lisha-checkpoint kick @someone`, and it handles it, even with multiple mentions at once. when one of its messages needs to go, i paste the message link or timestamp into `/lisha-delete` and it's gone.

![kicking](https://res.cloudinary.com/rnrpiqkl/image/upload/v1797982900/kicking.jpg)

### landing page

visiting the vercel deployment directly shows a small status page instead of a blank 404, with a link to my portfolio and a button to dm me on slack for an invite. you can see it live at [lisha-checkpoint.vercel.app](https://lisha-checkpoint.vercel.app/).

### strictly mine

everything is locked to my slack user id. in threads, it silently ignores everyone else so it doesn't hijack conversations. but if someone else tags it, dms it, clicks the recap button, or runs `/lisha-delete`, it tells them off. try to delete something and you get:

> uh oh! looks like someone is trying to be alisha :loll: (only she can command me to delete messages)

### run it locally

clone the repo and install the dependencies:

```bash
git clone [https://github.com/your-username/lisha-checkpoint.git](https://github.com/your-username/lisha-checkpoint.git)
cd lisha-checkpoint
pip install -r requirements.txt
```

create a `.env` file in the root folder with these variables:

- `SLACK_BOT_TOKEN`: bot token (`xoxb-...`) for posting, reading threads, and inviting users
- `SLACK_SIGNING_SECRET`: verifies incoming requests are actually from slack
- `SLACK_USER_TOKEN`: user token (`xoxp-...`) with channel write scopes for kicking users
- `GEMINI_API_KEY`: powers the ai replies
- `ALISHA_SLACK_USER_ID`: locks the entire bot to one user (swap with your own slack user id)
- `SLACK_CHANNEL_ID`: target channel for daily check-in prompts
- `PINGLISHA_GROUP_ID`: *(optional)* user group id for daily recap pings

> **note:** a few strings in the code are hardcoded for me (like `alisha`, `pinglisha`, `/lisha-delete`, and custom emojis like `:tickalisha:`), so swap those out with your own name, group, and emojis if you're self hosting it.

start the fastapi server:

```bash
uvicorn main:app --reload
```

if you're testing live slack events locally, expose port `8000` with a tunnel like `ngrok http 8000` and point your slack app's request url to `https://<your-ngrok-url>/slack/events`.

i didnt want to get tangled with it so i kept commiting and removing and improving.

## credits

- i used gemini to help build, and improve parts of this especially when troubleshooting vercel serverless timeouts. some boilerplate and helper snippets were copy pasted and adapted from slack's docs.
- my friend iqra drew the pfp for the bot.