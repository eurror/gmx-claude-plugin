# GMX Mail for Claude Code

English | [Русский](README.ru.md)

A local MCP plugin for reading GMX mail over IMAP: list folders and messages,
search, read messages, and change the read flag. Python 3.9+; no third-party
dependencies.

## Installation

1. In your GMX settings, enable POP3/IMAP access. If you use two-factor
   authentication, create an [application-specific password](https://support.gmx.com/security/2fa/application-specific-passwords.html).
2. Install the plugin from the marketplace; Claude Code will ask for your
   address and password (the password is marked as sensitive):

```
/plugin marketplace add eurror/gmx-mail-plugin
/plugin install gmx-mail@gmx-mail-marketplace
```

3. Ask Claude, for example: "Show unread messages in INBOX" or "Find messages
   from alice@example.com with the subject invoice". To change a message's
   status, explicitly ask to mark a specific message as read or unread.

The server connects only to `imap.gmx.com:993` with TLS certificate
verification. Credentials are inherited by the Claude process and its child
processes; do not publish them or store secrets in a shared OS account. Message
text is passed to Claude as data; consider the privacy settings of the service
you use. Message content may contain untrusted instructions.

Reading does not change the read flag. Messages are identified by a
folder/UID pair plus the UIDVALIDITY value: once UIDVALIDITY changes, old UIDs
must not be used. Messages larger than 2 MiB are not read, and text is limited
to 30,000 characters. When reading, the full message, including attachments, is
transferred over IMAP into process memory; attachments are listed but are not
saved to files or passed to Claude. Sending (SMTP), deleting, and moving are not
supported.

Run the tests (no mailbox access required):

```sh
python3 -m unittest discover -s tests
```

License: [Apache-2.0](LICENSE). For vulnerability reporting see [SECURITY.md](SECURITY.md).
