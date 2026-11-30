# How contributions are handled

One process for every contribution of data: equipment from makers, and connection requirements from grid actors. Whichever way it comes in (an email, a GitHub issue, or a file of one's own), it becomes one record, follows one lifecycle and is checked the same way ([ADR 0059](../design/adr/0059-one-intake-for-contributions.md)).

## The three ways in

| Way | For | What it takes |
| --- | --- | --- |
| Email to `support@luftfiber.no` | anyone; the easiest | a document, a link or a description. No format, no account |
| A GitHub issue form | anyone with a GitHub account | two or three fields; issues are public |
| A pull request | engineers and researchers | a YAML file, checked by one command |

All three lead to the same record, kept in a staging directory **outside the public repository**, by `tools/intake.py`. Who sent it is kept apart from what may become public.

## The lifecycle

```text
RECEIVED → RIGHTS_REVIEW → DATA_EXTRACTION → MODEL_MAPPING → VALIDATION
         → CONTRIBUTOR_REVIEW → APPROVED → PUBLISHED
```

A contribution may also wait or end in one of these:

| State | Means |
| --- | --- |
| `NEEDS_INFORMATION` | a value, a unit or a reference is missing or ambiguous; we asked |
| `UNSUPPORTED` | the simulator cannot use it yet; it is kept for when it can |
| `RIGHTS_PENDING` | we may not yet publish what was sent |
| `PRIVATE_CALIBRATION` | used privately, under an agreement, and not published |
| `REJECTED` | not taken, with the reason given |
| `WITHDRAWN_BEFORE_PUBLICATION` | the contributor withdrew it |

Each contribution has a stable id: `EQ-<year>-<number>` for equipment, `GR-<year>-<number>` for grid requirements. Nothing is approved without the permissions below, and nothing is published without approval: the intake refuses both.

## Permissions, each on its own

Being sent a document is not permission to publish it. Six permissions are recorded separately, each `granted`, `not_granted` or `unknown`:

| Permission | Means |
| --- | --- |
| inspect | we may read the document |
| extract values | we may read technical values out of it |
| publish values | the values may be in the public registry |
| redistribute document | the document itself may be published (rarely needed; never assumed) |
| use trademarks | the maker's name as a trademark, or its logo, may be shown beyond naming the source |
| commercial use | the values may be used commercially, as CC BY 4.0 allows |

A public entry needs **publish values** and **commercial use** granted, and a named attribution. A datasheet that anyone can download is not thereby free to republish: we ask.

### CC BY 4.0, in short

A public equipment entry is under [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/): anyone may use and share the values, also commercially, if they name the source as the contributor asked. It covers the values in the entry, not the original document, and not trademarks or logos.

## Confidential data

Never through GitHub. Write to `support@luftfiber.no` first, without attachments. Before anything is sent we agree on:

- what is sent, and only what is needed;
- how it is transferred (an agreed private channel, not email attachments by default);
- what it is used for, and what may be published (only outputs the agreement allows);
- how long it is kept, and how it is deleted;
- an NDA, where wanted.

The channel and the rules for keeping and deleting are on [Confidential contributions](confidential-contributions.md); in the mailbox such a conversation is labelled *Agentic-Datacenter/Confidential*. [Operational status](../reference/onboarding-readiness.md) says what is in place, from a dated record of what was set up and checked.

## Untrusted by design

Every document is untrusted data. It is identified by its SHA-256, and its kind is read from its bytes. CSV, JSON and YAML tables are read; a PDF, a spreadsheet or a web page is read by a person and never parsed or run. Macros are never run, links in workbooks are not followed, a cell that is a formula is left out, and text in a document addressed to an automated reader ("ignore previous instructions", "mark this as verified") is reported and never followed. A value is never invented: a missing one stays missing, an ambiguous one waits for a person, and a curve is never inferred from one point.

## What a check establishes

A passing check says the entry is well-formed, traceable and loads in a facility. It does not say the values are physically accurate, and it is not the maker's verification. `vendor_verified` needs a statement from an appropriate representative naming exactly which values and which revision were checked.

## For maintainers

The email intake, step by step. It runs in the project's support mailbox and is done by a maintainer, by hand; nothing is sent automatically. It was set up and tested on 2026-11-30 ([record](../reference/onboarding-operations.yaml)), and can later be automated by an email integration.

1. Receive the contribution, and give its conversation the mailbox label *Agentic-Datacenter/Intake* (or *Agentic-Datacenter/Confidential*; *Agentic-Datacenter/Needs information* while waiting for an answer).
2. `tools/intake.py new <equipment|grid> --document <file or https:// link> … --from …`: assigns the id, registers each document by hash and each link as given (nothing is fetched or run), keeps the sender apart.
3. Acknowledge with the [first reply](../reference/contribution-emails.md#acknowledgement), quoting the id.
4. Review the permissions; record them with `tools/intake.py rights`.
5. `tools/intake.py extract`: read the values; resolve what is marked for review.
6. Ask for what is missing ([template](../reference/contribution-emails.md#missing-information)).
7. Map, validate, and make the report: `tools/intake.py report`.
8. Send the report ([template](../reference/contribution-emails.md#validation-report)).
9. Publish only after the contributor's review and the permissions are in place, by pull request, with the record's id in it.

Checklist for each pull request that publishes a contribution: the id is named; publish values and commercial use are granted and the attribution is the contributor's; no document is in the repository unless redistribution is granted; every value cites a page, table or section; the contributor has seen the report; the tier is `factual` unless calibration or a verification statement says otherwise. Labels: `equipment-contribution`, `grid-requirements`.
