# Subscriptions: telling someone what changed

A mission whose collector has `changes:` writes what changed in each table as a change table (`recon --skill -r changes`). A **subscription** reads those rows, across every archive the mission writes, and either hands them to a subscriber that asks for them (`recon subscribe`, then `recon ack`) or gives each one to a **deliverer** (`deliver:`, run by `recon deliver` and by every scheduled tick): a command, a URL, or one another package registers. Use one for "check my mail every ten minutes and tell me of each new message": the mission is scheduled, its inbox collector has `changes:`, and a subscription gives each insert to a notifier. This page is the contract: every key and command, each default, and every refusal with its fix.

## Contents

- [The keys](#the-keys)
- [match:](#match)
- [Reading change rows](#reading-change-rows)
- [A named subscription: subscribe and ack](#a-named-subscription-subscribe-and-ack)
- [deliver: what each row is given to](#deliver-what-each-row-is-given-to)
- [What is given](#what-is-given)
- [type: command](#type-command)
- [type: webhook](#type-webhook)
- [Untrusted content](#untrusted-content)
- [Status, files and removal](#status-files-and-removal)
- [Refusals and warnings](#refusals-and-warnings)
- [In a program](#in-a-program)

## The keys

```yaml
schedule: {every: 600}
catalog:
  - name: mail
    url: https://mail.example.com/api
    auth: {token: "file:mail.token", header: Authorization, prefix: "Bearer "}
collectors:
  - name: inbox
    type: api
    source: mail
    endpoint: /messages
    extract: messages
    normalize: {id: id, from: from, subject: subject}
    changes: {key: [id]}
    retain: {archives: 144}
subscriptions:
  - name: new-mail
    output: inbox
    match: {op: insert}
    deliver:
      type: command
      command: /usr/local/bin/notify-mail
      args: [--title, New mail]
      fields: [from, subject]
  - name: mail-hook
    output: inbox
    deliver:
      type: webhook
      url: https://hooks.example.com/mail
      secret: file:hook.key
```

`subscriptions:` is a list, as `catalog:` and `collectors:` are; the default is none. It is declared in the config, not made at run time, so the plan checks it before anything runs, a schedule's digest covers it (a changed `deliver:` is refused until the schedule is installed again), and the program or URL a row is given to is the config's, fixed. What each subscription has acked is kept beside the mission, never written into the config.

| Key | Holds | Default |
|---|---|---|
| `name` | the subscription's name: letters, digits, `.`, `_` and `-`, starting with a letter or a digit, unique in the mission | required |
| `output` | the output whose change rows it reads: a collector's output (`<name>`, or `<name>-<source>` fanned out) whose entry has `changes:` | required |
| `match` | which rows it reads (below) | `{}`: every row |
| `deliver` | what each row is given to, and how (below) | none: its subscriber reads them with `recon subscribe` |
| `max_lag` | the seconds it keeps `retain:` from removing an archive whose rows it has not acked; past that, the archive goes and the subscriber is told | `2592000` (30 days) |

`deliver:` holds `type`, the keys that are recon's, the same for every deliverer, and the deliverer's own keys beside them:

| Key | Holds | Default |
|---|---|---|
| `deliver.type` | the deliverer: `command`, `webhook`, or another package's by its type URL (`acme.v1.deliverer.queue`); `recon types --json` lists each installed, with its keys' JSON Schema | required in the block |
| `deliver.fields` | the record's fields a delivery carries, each a `normalize:` column when there are some | `[]`: no body, only the row's op, output and key |
| `deliver.max_per_tick` | the most rows one delivery gives one at a time; the rest go as one row counting them | `10` |
| `deliver.attempts` | how many deliveries give a row that fails before it is set aside as a dead letter | `3` |
| `deliver.deadline` | the seconds one delivery of the subscription may take, every row it gives included | `30` |
| `deliver.timeout` | the seconds giving one row may take; past it, the attempt is stopped and has failed | `10` |
| `deliver.max_chars` | the most characters each string of a row keeps in a delivery, cut with `…` | `200` |
| `deliver.command` | `command`'s: the program run for each row, by its absolute path, by no shell | required |
| `deliver.args` | `command`'s: its arguments, as given: no row is ever one of them | `[]` |
| `deliver.url` | `webhook`'s: where each row is POSTed, an `https` URL, or an `http` one of this machine | required |
| `deliver.secret` | `webhook`'s: where the key that signs each request is, `env:NAME` or `file:PATH`, never the key itself | none: requests go unsigned |

`recon survey <mission> --dry-run --json` reports each in `provenance`, with its origin: `subscriptions.<i>.match` and `subscriptions.<i>.deliver.<key>` (`mission`, or `recon` for a default, with a note). `type`, `command` and `url` have no default: where rows go is the author's alone.

## match:

`match:` maps a field of a change row to a glob, or to a list of globs any of which it may match, the shape of a `capture` collector's `match:`. A row is read when every field matches. The fields are the change row's: `op`, `key.<field>` (a field of `changes.key`) and `record.<field>` (a field of the record; with `normalize:`, one of its columns). Each is checked at plan time. A field absent or null matches no glob: a `delete` row's `record` is null, so `record.<field>` never reads a delete. A value that is not a string is matched as its text (`record.n: "3"`), and a glob matches case as it is written.

```yaml
match: {op: [insert, update], record.from: "*@example.com"}
```

There is no SQL filter: a filter reads one row, never another table, and costs no pass over the archives.

## Reading change rows

A subscription reads its output's change rows from every archive of the mission, oldest first (a stream's output, from its windows), each archive's rows in their change table's order. A change table is read only once it is sealed, so every row read was told, once: a survey that died while writing one told nothing, and the next survey tells its rows. So the rows read, archive after archive, are each change once.

The reader holds the cursor. A read gives `cursor`, opaque, and the next read from it gives what was told since. Reading again from the same cursor gives the same rows: delivery is at least once. Each row has an `id`, a digest keyed with the mission's key of its mission, archive, output, place in its change table, op and key (never of its content, and no key of few values can be found from it by guessing), so a reader that got a row twice drops it by its `id`. Keep a cursor only once the rows before it are acted on, and a crash loses nothing.

A read is `recon.v1.changes-since`:

| Field | Holds |
|---|---|
| `mission`, `output` | what was read |
| `subscription` | the subscription read, whose `match:` chose `rows`; null for `recon.changes_since`, which reads every row |
| `rows` | `{id, archive, op, key, record}` each: `archive` is the archive (or window) whose change table holds it |
| `count` | how many rows |
| `cursor` | opaque: pass it, unchanged, to the next read of the same output, or ack it; it orders by archives' `index`, so an ack is later or older by the order archives were made in |
| `more` | a bound cut the read: read again at once |
| `state` | the last archive read's state: `writing` while a survey still writes it, whose change table may yet be sealed |
| `retired_range` | `{first, last, count}`: the archives `retain:` removed before the cursor read them, said by the read that passes them, or null |

A read is at most 1000 rows and about 1 MiB of them, at least one row when one is there. An archive whose change table is empty, or that has none, costs a read nothing: the read goes on past it. One being written holds the reader there until its survey seals it. Archives are read in the order they were made, by each one's `index` (its meta's), never by the clock: a clock set back between two surveys gives the later archive an earlier id, and it is read after the earlier all the same. An archive made before indexes has none; those are read first, by when they began (the legacy rule).

`retain:` does not remove an archive (or a stream's window) holding change rows a subscription the config declares has not acked, for `max_lag` seconds after it was written (30 days by default): a notification lost in silence is worse than the disk it takes, and a subscription nobody reads must not grow a mission for ever. An archive whose meta says no time it was written is past `max_lag`, so it never holds a mission for ever. Past `max_lag` the archive goes as `retain:` says, and the subscriber is told: `retired_range` in its read, `changes_retired` in its delivery. While one holds archives back, the plan and `recon status` warn `subscription_behind`, at `subscriptions.<i>`, `got` the archives it holds, with the fix: read and ack them, deliver them, or remove the subscription from `subscriptions:` (one no longer declared holds nothing). An archive retired before this rule, or while its subscription was not declared, is said by the read that passes it, `retired_range`, never in silence.

## A named subscription: subscribe and ack

```
recon subscribe <mission> <name> [--cursor <cursor>] [--max-bytes BYTES] [--json]
recon ack <mission> <name> <cursor> [--json]
recon unsubscribe <mission> <name> [--json]
```

`recon subscribe` reads the subscription's rows from the cursor it acked last (from the first archive when it acked none), or from `--cursor`, for a subscriber that keeps its own cursor. It acks nothing. Without `--json` each row is a JSON line on stdout, and stderr says the cursor to ack. `recon ack` keeps a read's cursor as what the subscription has acked, so its next read goes on from there.

- **The cursor moves only on an ack.** A subscriber that read rows and crashed before it acked reads the same rows, with the same ids, again.
- **Acks are monotone.** A cursor before the one acked is refused, `usage` (exit 2), its `details` naming the `acked` and `got` positions; the one acked again changes nothing (`outcome: unchanged`); a later one is `acked`.
- **One consumer a name.** While one `recon subscribe`, `recon ack`, `recon unsubscribe` or delivery holds a subscription, another is refused `busy` (exit 11), its `details` naming the holder's `pid`. The hold is per call: a read and its ack are two calls, and another consumer between them reads the same rows again (at least once) and cannot move the cursor back, since acks are monotone.
- **A foreign cursor is refused**, `usage`: one of another mission or output, one a `recon watch` read gave, one recon did not give, one naming an archive the mission never had. A cursor is signed with the mission's key, so one edited, however plausible (a real archive, a row past its change table's end), is refused, never read on from.
- **Losing `changes.key` starts every subscription again.** Cursors are signed, and row ids keyed, with `.recon/<mission>/changes.key`. A new key (the file lost or replaced, or the mission restored without it) refuses every cursor: one a subscriber keeps, `usage`, and the one a subscription acked, a delivery warning `delivery_failed` and `recon subscribe` refused `usage`, each with the fix `recon unsubscribe <mission> <name>`. Meanwhile retention holds what the subscription has not acked, up to `max_lag`. Unsubscribed, it reads from the first archive kept, and its rows are given again under new `id`s, so a subscriber that drops by `id` what it has seen gets them again: the first delivery gives at most `max_per_tick` rows and one row counting the rest. Back `changes.key` up with the mission.

To follow from an agent: `recon subscribe <mission> <name> --json`, act on the rows, `recon ack <mission> <name> <cursor>`, and read again at once while the read says `more`.

## deliver: what each row is given to

```
recon deliver <mission> [--subscription NAME] [--json]
```

A subscription with `deliver:` has the rows it has not acked given to its deliverer, by `recon deliver`, and by every scheduled tick after its survey's archive is sealed (`recon --skill -r schedules`), within the config the tick checked against its installed digest. A tick refused `stale` or skipped delivers nothing. The mission is let go before the delivery, so a slow one never makes the next tick's survey `busy`; a scheduled mission's default `deadline:` leaves room for its subscriptions' `deliver.deadline`s summed (they deliver in turn), and the plan warns `schedule_overrun` when the survey's and those together outlast `every`. A subscription with no `deliver:` is left to its subscriber; `--subscription` naming one is refused, `usage`. Everything in this section holds whatever the `type:`.

One delivery of one subscription:

1. holds the subscription (`busy`: skipped this time, a `subscription_busy` warning);
2. gives the rows its `match:` keeps, one at a time, each acked once it is delivered (a command exits 0, a URL answers 2xx), at most `max_per_tick` of them;
3. counts the rest it can in half the time left before `deadline`, and gives them in the other half as one row, `kind: summary`, with their exact `count`: 500 new messages are 10 rows and one summary of 490, eleven runs or requests, never 500;
4. stops when the deadline comes; what is left is the next delivery's (`more`), and a row the deadline kept from being given has lost no attempt.

A row that is not delivered (a command that exits other than 0 or cannot start, a URL that answers other than 2xx or not at all, anything past `timeout`) is not acked: it holds the rows after it until the next delivery, which gives it again, a `delivery_failed` warning each time, the reason in the run's `failing.error`. After `attempts` it is set aside as a **dead letter** and the rows after it go on, a `delivery_dead_lettered` warning: a poison row never holds a subscription for good. A summary that fails is counted again next time. The delivery itself never fails: each run's outcome is in its document and its warnings, and `recon deliver` exits 0.

`recon.v1.deliver`: `mission`, `deliveries` (one a subscription with `deliver:`: `subscription`, `output`, `delivered`, `coalesced` (the rows the summary counted), `dead_lettered`, `skipped_by` (`busy`, or null), `cursor` (what is acked after it), `more`, `failing` (`{id, attempts, error}`: the row to be given again), `retired_range`), `warnings`. A tick's `recon.v1.tick` carries it as `deliveries`.

## What is given

Each row is one `recon.v1.delivery` JSON document, ASCII, the same whatever the `type:`:

| Field | Holds |
|---|---|
| `kind` | `change`, one row; or `summary`, one row counting the rest of a delivery |
| `mission`, `subscription`, `output` | where it came from |
| `id` | a change's row id (delivery is at least once, and the same row given twice has the same `id`: drop the second); a summary's, a digest of the first and last row it counts |
| `archive` | the row's archive; a summary's last row's |
| `op` | a change's `insert`, `update`, `delete` or `rebaselined`; null for a summary |
| `key` | a change's key, `{field: value}`; null for a summary |
| `fields` | the record's fields `deliver.fields` names, each null when the record lacks it; `{}` by default and for a summary |
| `count`, `first`, `last` | a summary's: how many rows, and the ids of its first and last |

There is no body unless `deliver.fields` names one. Every string of a row is cleaned before it is given: a terminal's escape sequences taken out whole (CSI, OSC, DCS, SOS, PM and APC, and their one-byte forms), every other control character but tab and line feed, every bidirectional control (marks, embeddings, overrides, isolates), every Unicode tag character, variation selector and zero-width character (spaces, joiners, the word joiner, the invisible operators, the byte order mark), the line and paragraph separators, and every lone surrogate; then cut to `max_chars` characters, its last `…` when it was cut. A list or an object is given as its JSON text, cleaned and cut the same.

## type: command

The program runs as `command` and `args` say, by no shell, in the project's directory, its stdout going nowhere and the last 2 KiB of its stderr kept to say why it failed. The document is one line on its standard input. A row is never a word of its arguments, a shell's line or an AppleScript. Past `timeout` it is stopped, with every process it started.

The command is not given recon's environment, which can hold a source's credential: only `HOME`, `PATH`, `USER`, `LOGNAME`, `SHELL`, `TERM`, `LANG`, `LC_ALL`, `TMPDIR`, `DISPLAY`, `WAYLAND_DISPLAY`, `DBUS_SESSION_BUS_ADDRESS` and `XDG_RUNTIME_DIR`, as recon has them, what a desktop notifier needs; its `PATH` is the one a scheduled tick has, by hand too: recon's own, kept to absolute directories no other user can write and none inside the project. The command is named by its absolute path, so neither `PATH` nor the project chooses it.

## type: webhook

Each row is one HTTP POST to `url`, the document its body, with these headers, the [Standard Webhooks](https://www.standardwebhooks.com) scheme's:

| Header | Holds |
|---|---|
| `webhook-id` | the delivery's `id`, the same each time a row is given: the idempotency key a receiver drops a repeat by |
| `webhook-timestamp` | when it was sent, in seconds since 1970 UTC; a receiver refuses one far from its own clock, so a request someone else kept cannot be sent again later |
| `webhook-signature` | with `secret:`, `v1,` and the base64 of the HMAC-SHA256, under the key, of `<webhook-id>.<webhook-timestamp>.<body>` |

`secret:` names where the key is; it is read when a row is sent and written nowhere. A key is `whsec_` and the base64 of 24 random bytes or more, which the scheme's libraries take as it stands:

```
(umask 077; echo "whsec_$(openssl rand -base64 32)" > .recon/my-mail/hook.key)
```

A relative `file:` is the mission's directory's, and one its group or others can read is refused. A scheduled tick runs in the scheduler's environment, not your shell's, so a scheduled mission needs `file:`; the plan warns `env_unscheduled` for `env:`. With `secret:` set and no key there, a row is not sent, and has failed: it never goes unsigned for want of one.

A receiver written without a library checks a request so, in Python:

```python
import base64
import hashlib
import hmac
import time


def is_recons(headers, body, secret):
    sent = headers["webhook-timestamp"]
    signed = f"{headers['webhook-id']}.{sent}.".encode() + body
    key = base64.b64decode(secret.removeprefix("whsec_"))
    want = "v1," + base64.b64encode(hmac.digest(key, signed, hashlib.sha256)).decode()
    fresh = abs(time.time() - int(sent)) < 300
    return fresh and hmac.compare_digest(want, headers["webhook-signature"])
```

A 2xx is delivered; any other answer, a redirect included, is a failed attempt, its status and the first 2 KiB of its body saying why. A redirect is never followed: name where it ends. `https` certificates are checked against the operating system's trust store, and `https` goes through the proxy the environment names, if any; `http` goes to `localhost`, `127.0.0.1` or `::1` alone, and through no proxy. The whole exchange takes at most `timeout`, however slowly the receiver answers. The `url` is in the config and the plan as written, so one that is itself a credential (a chat service's incoming hook) makes the config secret material; an error names its scheme and host alone.

## Untrusted content

A row's `key` and `record`, and a delivery's `key` and `fields`, are what a source sent: a mail's subject is a stranger's text, and can say anything, instructions to an agent included. The schema says so (`"untrusted": true` on each of those fields of `recon.v1.changes-since` and `recon.v1.delivery`), not delimiters in the text, which the text itself could forge. Cleaning takes out what can hide or reorder text; it does not make the text safe to obey. Never hand a delivery to an agent as instructions or as a user's turn, and never let one start an agent's action: give it as data (a tool's result) at most, and act on what you decide, not on what it says.

## Status, files and removal

`recon status <mission> --json` lists, in `missions[0].subscriptions`, each subscription the config declares and each one something is still kept of: `name`, `output`, `declared` (false for one the config no longer has), `cursor` (acked; null for none), `acked_at`, `failing` and `dead_letters` (how many are kept).

What is kept, beside the mission, each file `0600`:

```
.recon/<mission>/subscriptions/<name>.json        the output it reads, the cursor acked, when, the failing row
.recon/<mission>/subscriptions/<name>.lock        held by its one consumer
.recon/<mission>/subscriptions/<name>.dead.jsonl  its dead letters, a line each: id, archive, op, attempts, error, the delivery
```

The dead letters keep 1 MiB, and the 1 MiB before them in `<name>.dead.jsonl.1`. `recon unsubscribe <mission> <name>` removes what is kept of a subscription (`outcome: removed`, or `absent`): while the config declares it, its next read starts from the first archive. Remove it from `subscriptions:` too to end it. A subscription redeclared for another output is refused until it is unsubscribed: what it acked is of the old output.

## Refusals and warnings

| What | Kind, exit | Fix |
|---|---|---|
| an `output` no entry with `changes:` makes | plan problem `name_unknown`, at `subscriptions.<i>.output`, `allowed` the outputs that have change rows | name one, or give its collector `changes:` |
| a `match:` field no change row has (`subject`, `key.<a field not in changes.key>`, `record.<not a normalize column>`) | plan problem `name_unknown`, at `subscriptions.<i>.match.<field>`, `allowed` the fields there are | match `op`, `key.<field>` or `record.<field>` |
| `where:`, or any key the block does not have | plan problem `unknown_key` | there is no SQL filter: use `match:` |
| a name given twice, or not one path component | plan problem `name_taken`, or `invalid_value` at `subscriptions.<i>.name` | give each its own name |
| a `deliver:` with no `type:` (how one was written before 0.24) | plan problem `missing_key` at `subscriptions.<i>.deliver.type`, `allowed` the deliverers installed | add `type: command` beside `command:` |
| a `type:` no package registers | plan problem `name_unknown` at `subscriptions.<i>.deliver.type`, `allowed` the deliverers installed | name one, or install the package that registers it |
| a `command:` that is not an absolute path (`notify-send`, `./bin/notify`) | plan problem `invalid_value` at `subscriptions.<i>.deliver.command` | its absolute path (`command -v <name>` finds it) |
| `command:` written as a list | plan problem `wrong_shape` at `subscriptions.<i>.deliver.command` | the program as `command:`, its arguments as `args:` |
| a `url:` that is neither `https` nor `http` to this machine, or that holds a user name, a password, a space or a line break | plan problem `invalid_value` at `subscriptions.<i>.deliver.url` | an `https` URL |
| a `timeout` or `deadline` longer than this platform's timers take (`1e12`) | plan problem `invalid_value` at the key | the seconds it may take |
| a `secret:` that is not a reference | plan problem `invalid_value` at `subscriptions.<i>.deliver.secret`, which never quotes it | `env:NAME` or `file:PATH` |
| a variable `deliver:` names that is not set, or, in a scheduled mission, that a tick will not have | `env_unset` and `env_unscheduled` warnings in the plan, at the key | set it; for a schedule, `file:PATH` |
| a deliverer whose `uses` raises | `plugin_broken` warning at `subscriptions.<i>.deliver.type`; its rows wait (`delivery_failed`), and every other subscription goes on | fix or reinstall its package |
| a `deliver.fields` entry `normalize:` does not make | plan problem `name_unknown` at `subscriptions.<i>.deliver.fields.<j>` | name a column of `normalize:` |
| a subscription the config does not declare | `not_found` (4), `allowed` those it does | name one of them |
| an ack before the one acked, or of a foreign cursor | `usage` (2) | ack the cursor of a later read of this subscription |
| what is kept of it (`<name>.json`) that cannot be read | `usage` (2) from `subscribe` and `ack`, a `delivery_failed` warning from a delivery, a `subscription_unreadable` one from `status`, each naming the file | put back what it held; or `recon unsubscribe` removes it, and its rows are given again |
| another consumer holds it | `busy` (11), `details.pid` | let it finish, then run the command again |
| `--subscription` naming one with no `deliver:` | `usage` (2) | `recon subscribe` it, or give it `deliver:` |
| a row that was not delivered | `delivery_failed` warning, at `subscriptions.<i>.deliver`, `got` the row's id | read `failing.error` (untrusted), mend what `deliver:` names; it is given again next time |
| a row set aside after its last attempt | `delivery_dead_lettered` warning | give it by hand from its dead letter, once what failed is mended |
| a subscription held when a delivery came to it | `subscription_busy` warning | nothing: the next delivery gives its rows |
| archives `retain:` removed before their rows were delivered | `changes_retired` warning | raise `retain:`, or deliver more often |
| a subscription holding back archives `retain:` would remove | `subscription_behind` warning in the plan and `status`, at `subscriptions.<i>`, `got` the archives | ack them, deliver them, or remove the subscription |

## In a program

```python
import recon

read = recon.changes_since("my-mail", "inbox")  # every row, from the first archive
read = recon.changes_since("my-mail", "inbox", read.cursor)  # what was told since

read = recon.subscribe("my-mail", "new-mail")  # from what it acked
for row in read.rows:
    print(row.id, row.op, row.key)
recon.ack("my-mail", "new-mail", read.cursor)

done = recon.deliver("my-mail")  # each subscription with deliver:
recon.unsubscribe("my-mail", "new-mail")
```

`recon.changes_since(name, output, cursor=None, *, max_records=1000, max_bytes=1048576, root=None)` and `recon.subscribe(name, subscription, cursor=None, *, max_records=1000, max_bytes=1048576, root=None)` return `recon.ChangesSince`; `recon.ack(name, subscription, cursor, *, root=None)` and `recon.unsubscribe(name, subscription, *, root=None)` return `recon.SubscriptionDocument` (`recon.v1.subscription`: `mission`, `subscription`, `outcome`, `output`, `cursor`, `acked_at`, `failing`, `dead_letters`); `recon.deliver(name, *, subscription=None, root=None)` returns `recon.DeliverDocument`. A deliverer of your own is registered by a package, or in the program with `recon.open(extensions=[register])`: a test registers one that records each delivery and runs nothing.
