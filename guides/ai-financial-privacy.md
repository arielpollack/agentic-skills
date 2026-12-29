# Use AI on your financial data: 3 levels of privacy

If you are nervous about giving AI your financial data, the worry is justified. You can still lower the risk a lot. This guide has 3 levels, from the fastest to the safest. More control and privacy takes more time and is less automatic.

**What you need:** for level 1, the AI app you already use. For level 2, some manual work on your files. For level 3, a fairly strong computer.

From the post: https://x.com/arielplk/status/2137084775831654647

Looking for something to do with the data? Try the [2027 financial plan prompt](../prompts/2027-financial-plan.md).

## Three rules at every level

1. Never write passwords or codes in the chat.
2. Never give it permission to move money or take actions. It may only view and download reports.
3. Check the numbers before you make a decision.

## Level 1, the fastest: cloud, without training on your data

This takes about two minutes.

Even if you pay for ChatGPT, Gemini or Claude, some of them train their models on your chats by default. Before you start, open the privacy settings and turn that off. In Claude, also turn off Memory before your first message. On Business and Work accounts, training is usually off already.

**Good to know:**

- With training off, your data still goes through their servers.
- A temporary chat, an incognito chat, or asking the AI to "forget" is not magic. The conversation is still kept on their side for about a month or two.
- Your browser's incognito mode does not help here at all.

## Level 2, the middle: cloud, without knowing it is you

This takes more manual work.

Do not give the AI access to the sites. Download the reports yourself, and remove identifying details before you upload them: your name, ID number, account numbers and card numbers. Leave only amounts, interest rates and business names.

You do not have to go page by page:

- Run a free tool on your computer that cleans the files for you. For Hebrew there is [GolemPII](https://github.com/cordwainersmith/golempii), for example. It needs a little technical setup.
- Or ask an AI to write a script, and run it yourself on your computer.

**Do not let a cloud AI open the untouched files to "clean" them.** At that moment, they have already been sent to it.

At the end, look over the files yourself to make sure nothing was missed.

## Level 3, the most private: everything stays on your computer

This is more technical, and slower.

You can run a local model directly on your computer, with an app such as [LM Studio](https://lmstudio.ai) or [Ollama](https://ollama.com), so no file ever leaves it.

**Keep in mind:**

- You need a fairly strong computer, with about 32 GB of memory.
- The results are still less sharp than the leading cloud models. It is good for reading and organizing reports, including in Hebrew. It is not enough on its own for complex tax and mortgage decisions.
- An "open" model that runs on someone else's website is not private. Your data still goes to their server.
