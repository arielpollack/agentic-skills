# Run your coding agents from your phone

Send a task from your phone, close your laptop, and let the agent keep working. When it has a question, you get a notification and answer from wherever you are.

This guide uses [T3 Code](https://t3.codes), a free, open source app that runs the coding agents you already have, such as Claude Code, Codex and Google Antigravity, with your own subscriptions.

**What you need:** a computer, a phone, and a coding agent you are already signed in to. An always-on machine is optional.

From the post: https://x.com/arielplk/status/2137838766559531103

## The quick way: let your agent set it up

Paste this into Claude Code, Codex or any other coding agent on your computer. It walks you through everything one step at a time.

```text
Help me run my coding agents from my phone with T3 Code. Go one step at a time, in plain language, and only move on once the current step works. Reply to me in the language I write in. Start by asking how I like to work, and adapt the setup to that.

First, my computer and phone:
Tell me to install T3 Code, then read the official guide at t3.codes/docs.
Follow it to walk me through installing T3 Code on my computer and my phone, and pairing them.
Have me turn on "Publish agent activity" on the computer (Settings > Sharing & access) and "Device Notifications" on the phone (Settings > Notifications), so questions from my agents reach my phone.
This part is done when I send a task from my phone and it runs on my computer.

Then ask if I also want an always-on machine. If I do:
Ask about my needs and budget, and help me pick a VPS, a cloud VM, or a home machine.
Set it up with me the same way, following the docs.
This part is done when my laptop is closed and a task I sent from my phone keeps running.

Rules:
Use official docs only. Never invent commands.
No passwords, keys, or codes in chat.
No open inbound ports.
Show me every sudo command before you run it.
If something breaks, tell me to open a T3 session on that machine and describe what's wrong.
```

The rest of this page explains what it sets up, and how to do it yourself.

## How it works

- **The host** is the computer your agents run on. It has your code and your agent logins.
- **Your phone** is a remote control. No agent runs on it.
- **T3 Connect** links the two. You sign in to the same account on both, and they find each other. The host connects outward through a tunnel, so you do not open ports on your router.

Your code and prompts go from the host to your AI provider, [not to T3's servers](https://t3.codes/docs/faq#does-my-code-go-to-t3-servers).

The host has to stay awake. If your laptop sleeps, its agents pause. That is what step 2 is for.

## Step 1: connect your phone to your computer

1. **Install T3 Code on your computer** from the [download page](https://t3.codes/download). It runs on macOS, Windows and Linux.
2. **Check your agents** in **Settings > Providers**. If Claude Code or Codex is already signed in on this computer, T3 Code uses that login.
3. **Turn on T3 Connect** in **Settings > Sharing & access**, and sign in.
4. **Install the phone app** from the [App Store](https://apps.apple.com/us/app/t3-code-remote-claude-more/id6787819824) or [Google Play](https://play.google.com/store/apps/details?id=com.t3tools.t3code), and sign in to the same T3 Connect account. Your computer shows up by itself.
5. **Turn on notifications**, so questions from your agents reach you:
   - On the computer: **Publish agent activity** in **Settings > Sharing & access**.
   - On the phone: **Device Notifications** in **Settings > Notifications**.
6. **Test it.** Send a small task from your phone, and watch it run on your computer.

Prefer to pair without an account? On the same network, turn on **Network access** in **Settings > Sharing & access**, create a pairing link, and add it in the phone app. Notifications still need T3 Connect. See [remote access](https://t3.codes/docs/remote-access).

## Step 2: add an always-on machine

This is what keeps agents working while your laptop is closed.

| Option | Cost | Setup | Good for |
|---|---|---|---|
| VPS (Hetzner, DigitalOcean, Vultr) | Low | Easy | Most people |
| Cloud VM (AWS, Google Cloud) | Higher | Medium | People already using that cloud |
| Home machine (mini PC) | Electricity | Easy | Reaching devices on your home network |

A good starting point is an Ubuntu LTS server with 2 to 4 vCPUs, and 4 GB of RAM for one or two agents or 8 GB for several. This is a rule of thumb, not an official requirement. Big builds and test suites need more.

For company code, ask your IT team before you put it on a machine of your own.

On the new machine, or by asking your agent to do it with you:

1. **Create a regular user** for the agents. Never run T3 Code as root.
2. **Install the `t3` command** by following the [install page](https://t3.codes/docs/install#command-line).
3. **Run `t3 up`** and open the sign-in link it prints. Use the same T3 Connect account. The machine appears on your phone next to your laptop.
4. **Keep it running.** Run `t3 service status` to check the [background service](https://t3.codes/docs/background-service). On Linux it can start at boot and keep running after you log out. If the status says `linger-disabled`, that page has the one command that fixes it.
5. **Sign in to your agents** on this machine, in **Settings > Providers**. It is a new computer, so it needs its own login.
6. **Test it.** Send a task from your phone, close your laptop, and check that the task keeps going.

A free T3 Connect account links up to 3 host machines. Phones and browsers do not count.

## Keep it safe

An agent with a terminal can do anything its user can do.

- **No open ports for T3 Code.** T3 Connect does not need any.
- **A separate user without sudo**, so a mistake cannot touch the system.
- **Approve new devices.** Turn on **Require approval for new devices** in **Settings > Sharing & access**. It is off by default. Approve a device only if the code on both screens matches.
- **A closed firewall.** On a VPS, allow SSH only from your own IP address. On Google Cloud use IAP, and on AWS use Session Manager. At home, leave the router alone.
- **No production secrets** on the machine. Keep production keys and database access somewhere else.
- **Treat pairing links and codes like passwords.** Do not paste them into chats or screenshots.

T3 Connect traffic goes through a Cloudflare tunnel. The connection is encrypted, but the docs do not promise end-to-end encryption. If that matters to you, connect over [Tailscale or your local network](https://t3.codes/docs/remote-access#pair-over-a-lan-or-private-network) instead.

## What to do with it

- **Move work in the middle.** Choose **Continue on another machine** from a thread's menu, or tell the agent to move it. The conversation and your uncommitted changes go along. Ignored files such as `.env` stay behind. The machines need to be [linked](https://t3.codes/docs/remote-access#continue-a-thread-on-another-machine) first.
- **Run routines.** Let an agent fix small bugs every night. See [routines](../routines/README.md).
- **Fix problems by asking.** If something breaks, open a thread on that machine and describe what is wrong. If you cannot connect at all, see [T3 Connect troubleshooting](https://t3.codes/docs/t3-connect-troubleshooting).
