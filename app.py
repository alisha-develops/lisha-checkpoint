import os
from dotenv import load_dotenv

load_dotenv()

import json
import re
from fastapi import FastAPI, Request, Response
from google import genai
from slack_bolt import App
from slack_bolt.adapter.fastapi import SlackRequestHandler
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from web import router as web_router

ALLOWED_USER_ID = os.environ.get("ALISHA_SLACK_USER_ID")
MUTE_WORDS = {"mute", "stop", "shush", "shhh" "quiet", "bye"}

gemini = genai.Client(api_key=os.environ.get("GEMINI_API_KEY"))

slack_app = App(
    token=os.environ.get("SLACK_BOT_TOKEN"),
    signing_secret=os.environ.get("SLACK_SIGNING_SECRET"),
    token_verification_enabled=False,
    process_before_response=True,
)

app = FastAPI()
handler = SlackRequestHandler(slack_app)

app.include_router(web_router)

def get_thread_messages(client, channel, thread_ts):
    """fetch every message in a thread, oldest first (slack is our memory)"""
    resp = client.conversations_replies(channel=channel, ts=thread_ts, limit=200)
    return resp["messages"]

def user_turn(text):
    return {"type": "user_input", "content": [{"type": "text", "text": text}]}

def model_turn(text):
    return {"type": "model_output", "content": [{"type": "text", "text": text}]}

def to_history(messages, bot_id):
    history = []
    for m in messages[-20:]:
        text = m.get("text", "").replace(f"<@{bot_id}>", "").strip()
        if not text:
            continue
        if m.get("user") == bot_id:
            history.append(model_turn(text))
        else:
            history.append(user_turn(text))

    while history and history[0]["type"] == "model_output":
        history.pop(0)

    return history


def ask_gemini(history):
    try:
        interaction = gemini.interactions.create(
            model="gemini-3.5-flash-lite",
            input=history,
            system_instruction=(
                "adopt the user's tone: casual, lowercase-friendly, direct, candid, and grounded. "
                "keep answers sharp and helpful without fluff, corporate speak, or forced slang."
            ),
        )
        return interaction.output_text or "nothing came back! try again?"
    except Exception as e:
        print(f"ERROR FROM GEMINI: {e}")
        return "my brain glitched! try again?"

def run_gemini_reply(client, channel, bot_id, question, thread_ts=None, reply_in_thread=True):
    history = []
    if thread_ts:
        try:
            messages = get_thread_messages(client, channel, thread_ts)
            history = to_history(messages, bot_id)
        except Exception as e:
            print(f"ERROR FETCHING THREAD: {e}")

    if not history:
        history = [user_turn(question)]

    answer = ask_gemini(history)

    post_kwargs = {
        "channel": channel,
        "text": answer,
    }
    if reply_in_thread and thread_ts:
        post_kwargs["thread_ts"] = thread_ts

    client.chat_postMessage(**post_kwargs)


def try_channel_action(client, channel, thread_ts, text, bot_id):
    """returns True if it handled an add/kick command, False to let gemini reply"""
    action_match = re.match(
        r"^(?:hey|hi|yo|pls|please|can you|could you)?[\s,]*(add|invite|kick|remove)\b",
        text.lower().strip()
    )
    if not action_match:
        return False

    target_ids = re.findall(r"<@([UW][A-Z0-9]+)(?:\|[^>]+)?>", text)
    target_ids = [uid for uid in target_ids if uid != bot_id]
    if not target_ids:
        return False

    action = action_match.group(1)
    is_add = action in ("add", "invite")

    user_client = None
    if not is_add:
        user_token = os.environ.get("SLACK_USER_TOKEN", "")
        if not user_token.startswith("xoxp-"):
            client.chat_postMessage(
                channel=channel,
                thread_ts=thread_ts,
                text="`SLACK_USER_TOKEN` is missing or not an `xoxp-` token"
            )
            return True
        user_client = WebClient(token=user_token)

    results = []
    for uid in target_ids:
        try:
            if is_add:
                client.conversations_invite(channel=channel, users=uid)
                results.append(f"added <@{uid}>!")
            else:
                user_client.conversations_kick(channel=channel, user=uid)
                results.append(f"kicked <@{uid}>!")
        except SlackApiError as e:
            err = e.response["error"]
            if err == "already_in_channel":
                results.append(f"<@{uid}> is already in here")
            elif err == "not_in_channel":
                results.append(f"<@{uid}> isn't in this channel")
            else:
                results.append(f"couldn't {action} <@{uid}> (`{err}`)")

    client.chat_postMessage(
        channel=channel,
        thread_ts=thread_ts,
        text="\n".join(results)
    )
    return True


def is_thread_muted(messages, bot_id, current_ts):
    for m in reversed(messages):
        if m.get("ts") == current_ts:
            continue
        raw_text = m.get("text", "").strip()
        if f"<@{bot_id}>" in raw_text:
            return False
        if m.get("user") == ALLOWED_USER_ID and raw_text.lower() in MUTE_WORDS:
            return True
    return False


@slack_app.event("app_mention")
def handle_mention(event, client, context):
    bot_id = context["bot_user_id"]
    channel = event["channel"]
    thread_ts = event.get("thread_ts") or event["ts"]

    if event.get("user") != ALLOWED_USER_ID:
        client.chat_postMessage(
            channel=channel,
            thread_ts=thread_ts,
            text="only alisha can use me and youre not her :pensiveline:",
        )
        return

    question = event["text"].replace(f"<@{bot_id}>", "").strip()
    if not question:
        client.chat_postMessage(
            channel=channel,
            thread_ts=thread_ts,
            text="yes?",
        )
        return

    if try_channel_action(client, channel, thread_ts, question, bot_id):
        return

    run_gemini_reply(client, channel, bot_id, question, thread_ts=thread_ts, reply_in_thread=True)

@slack_app.event("message")
def handle_message(event, client, context):
    if event.get("bot_id") or event.get("subtype"):
        return

    bot_id = context["bot_user_id"]
    channel = event["channel"]
    channel_type = event.get("channel_type")
    thread_ts = event.get("thread_ts")
    text = event.get("text", "")

    if channel_type == "im":
        if event.get("user") != ALLOWED_USER_ID:
            client.chat_postMessage(
                channel=channel,
                text="only alisha can use me and youre not her :pensiveline:",
            )
            return

        question = text.replace(f"<@{bot_id}>", "").strip()
        if not question:
            return

        run_gemini_reply(
            client,
            channel,
            bot_id,
            question,
            thread_ts=thread_ts,
            reply_in_thread=bool(thread_ts),
        )
        return

    if not thread_ts or f"<@{bot_id}>" in text:
        return

    if event.get("user") != ALLOWED_USER_ID:
        return

    try:
        messages = get_thread_messages(client, channel, thread_ts)
    except Exception as e:
        print(f"ERROR FETCHING THREAD: {e}")
        return

    if not messages or f"<@{bot_id}>" not in messages[0].get("text", ""):
        return

    question = text.strip()
    if not question:
        return

    if question.lower() in MUTE_WORDS:
        try:
            client.reactions_add(channel=channel, name="mute", timestamp=event["ts"])
        except Exception:
            pass
        return

    if is_thread_muted(messages, bot_id, event["ts"]):
        return

    if try_channel_action(client, channel, thread_ts, question, bot_id):
        return
    run_gemini_reply(client, channel, bot_id, question, thread_ts=thread_ts, reply_in_thread=True)


def trigger_modal(client, trigger_id, channel_id, thread_ts=None):
    metadata = json.dumps({
        "channel_id": channel_id,
        "thread_ts": thread_ts,
    })

    client.views_open(
        trigger_id=trigger_id,
        view={
            "type": "modal",
            "callback_id": "lisha_daily_modal",
            "private_metadata": metadata,
            "title": {
                "type": "plain_text",
                "text": "today's recap:"
            },
            "submit": {
                "type": "plain_text",
                "text": "send update"
            },
            "close": {
                "type": "plain_text",
                "text": "cancel"
            },
            "blocks": [
                {
                    "type": "input",
                    "block_id": "daily_details",
                    "label": {
                        "type": "plain_text",
                        "text": "what happened today?"
                    },
                    "element": {
                        "type": "rich_text_input",
                        "action_id": "details",
                        "placeholder": {
                            "type": "plain_text",
                            "text": "write your update..."
                        }
                    }
                },
                {
                    "type": "input",
                    "block_id": "daily_picture",
                    "optional": True,
                    "label": {
                        "type": "plain_text",
                        "text": "attach pictures"
                    },
                    "element": {
                        "type": "file_input",
                        "action_id": "picture"
                    }
                }
            ]
        }
    )


def extract_ts_from_input(text):
    """
    extracts timestamp from either a raw ts string (e.g. 1712345678.123456)
    or a slack message link (e.g. https://workspace.slack.com/archives/C1234/p1712345678123456)
    """
    text = text.strip()

    url_match = re.search(r"/p(\d{10})(\d{6})", text)
    if url_match:
        return f"{url_match.group(1)}.{url_match.group(2)}"

    ts_match = re.search(r"\d{10}\.\d{6}", text)
    if ts_match:
        return ts_match.group(0)

    return None

@slack_app.command("/lisha-delete")
def handle_lisha_delete(ack, body, client):
    ack()

    user_id = body["user_id"]
    channel_id = body["channel_id"]

    if user_id != ALLOWED_USER_ID:
        try:
            client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text="uh oh! looks like someone is trying to be alisha :loll: (only she can command me to delete messages)"
            )
        except Exception as e:
            print(f"ERROR SENDING DELETE WARNING: {e}")
        return

    target_ts = extract_ts_from_input(body.get("text", "").strip())
    if not target_ts:
        try:
            client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text="usage: `/lisha-delete [message_link_or_timestamp]`"
            )
        except Exception as e:
            print(f"ERROR SENDING USAGE WARNING: {e}")
        return

    try:
        client.chat_delete(channel=channel_id, ts=target_ts)
        client.chat_postEphemeral(
            channel=channel_id,
            user=user_id,
            text="message successfully deleted!"
        )
    except Exception as e:
        print(f"ERROR DELETING MESSAGE: {e}")
        try:
            client.chat_postEphemeral(
                channel=channel_id,
                user=user_id,
                text=f"failed to delete message: {e}"
            )
        except Exception:
            pass

@slack_app.action("open_lisha_modal")
def handle_button_click(ack, body, client):
    ack()

    clicker_user_id = body["user"]["id"]
    channel_id = body["channel"]["id"]
    thread_ts = body["message"].get("thread_ts") or body["message"]["ts"]

    if clicker_user_id != ALLOWED_USER_ID:
        try:
            client.chat_postEphemeral(
                channel=channel_id,
                user=clicker_user_id,
                thread_ts=thread_ts,
                text="YOU ARE NOT ALISHA GRR"
            )
        except Exception as e:
            print(f"ERROR SENDING EPHEMERAL MSG: {e}")
        return
    try:
        trigger_modal(
            client=client,
            trigger_id=body["trigger_id"],
            channel_id=channel_id,
            thread_ts=thread_ts
        )
    except Exception as e:
        print(f"ERROR OPENING MODAL FROM BUTTON: {e}")


@app.get("/api/cron-checkpoint")
@app.post("/api/cron-checkpoint")
async def cron_checkpoint():
    try:
        channel_id = os.environ.get("SLACK_CHANNEL_ID")
        parent_msg = slack_app.client.chat_postMessage(
            channel=channel_id,
            text=f"helloo <@{ALLOWED_USER_ID}>! how was your dayy? :3"
        )
        parent_ts = parent_msg["ts"]

        slack_app.client.chat_postMessage(
            channel=channel_id,
            thread_ts=parent_ts,
            text="click below to share your daily update!",
            blocks=[
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": "click below to share your daily update:"
                    }
                },
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {
                                "type": "plain_text",
                                "text": "share daily update"
                            },
                            "action_id": "open_lisha_modal"
                        }
                    ]
                }
            ]
        )
        return {"status": "success"}
    except Exception as e:
        print(f"ERROR IN CRON CHECKPOINT: {e}")
        return {"status": "error", "message": str(e)}

@slack_app.view("lisha_daily_modal")
def submit_daily_update(ack, view, client):
    ack()

    metadata = json.loads(view["private_metadata"])
    channel_id = metadata["channel_id"]
    thread_ts = metadata.get("thread_ts")

    state = view["state"]["values"]
    details_block = state["daily_details"]["details"]["rich_text_value"]

    picture_block = state.get("daily_picture", {}).get("picture", {})
    picture_files = picture_block.get("files", [])

    group_id = os.environ.get("PINGLISHA_GROUP_ID", "")

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    # f"hi hello <!subteam^{group_id}>!\n"
                    # "here is what lisha has to say today:"
                    "hi hello! here is what lisha has to say today:"
                )
            }
        },
        details_block
    ]

    for picture in picture_files:
        blocks.append({
            "type": "image",
            "slack_file": {
                "id": picture["id"]
            },
            "alt_text": picture.get("name", "attached picture")
        })

    # main_text = f"hi <!subteam^{group_id}>! here is what lisha has to say today!"
    main_text = "hi hello people! here is what lisha has to say today!"

    post_kwargs = {
        "channel": channel_id,
        "text": main_text,
        "blocks": blocks
    }

    if thread_ts:
        post_kwargs["thread_ts"] = thread_ts
        post_kwargs["reply_broadcast"] = True

    try:
        client.chat_postMessage(**post_kwargs)

        client.chat_postMessage(
            channel=channel_id,
            text=":threadparrot:"
        )

        if thread_ts:
            try:
                client.reactions_add(
                    channel=channel_id,
                    name="tickalisha",
                    timestamp=thread_ts
                )
            except Exception as rx_err:
                print(f"ERROR ADDING REACTION: {rx_err}")

    except Exception as e:
        print(f"ERROR POSTING DAILY UPDATE: {e}")


@app.post("/slack/events")
async def slack_events(req: Request):
    if req.headers.get("x-slack-retry-num"):
        return Response(status_code=200)
    return await handler.handle(req)