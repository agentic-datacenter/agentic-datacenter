# Confidential contributions

Most contributions are public: a datasheet, a link, a requirement anyone can read. Some are not: unpublished performance data, measurements from a site, a connection agreement. This page says how those are received. It applies to equipment makers, grid actors and data center operators alike.

## Before anything is sent

1. **Write first, without attachments,** to [support@luftfiber.no](mailto:support@luftfiber.no?subject=Confidential%20contribution) and say what you would like to share. Never put confidential material in a GitHub issue or pull request: they are public.
2. **We agree on the terms with you in writing, by email,** before you send it:
    - what it may be used for (for example: to calibrate a model of one product);
    - what of it, if anything, may be published, such as a fitted parameter or an error figure, and in what form;
    - how long it is kept, and when it is deleted;
    - whether a non-disclosure agreement is needed. If it is, we sign yours or agree one with you; Luftfiber AS signs for the project.
3. **We ask for no more than the purpose needs.** Anonymised or aggregated data is preferred where it serves.

## How it is received

You get a folder of your own in a restricted Google Drive folder owned by the project's mailbox. The folder is shared only with the addresses you name, and with nobody else; it inherits no other access. Upload there. Email attachments are not used for confidential material.

In the project's mailbox, the conversation is labelled *Agentic-Datacenter/Confidential*, and the contribution is registered with its own number (`tools/intake.py`). Calibration data kept private is held in the state `PRIVATE_CALIBRATION` (`tools/intake.py move <id> PRIVATE_CALIBRATION`). No document of it is ever committed to the repository: staging is outside it.

## Keeping and deleting

- It is kept for as long as agreed, and at most twelve months after the work it was given for ends, unless you agree to longer.
- You may ask at any time for it to be deleted. It is deleted within 30 days, from the folder and from the intake's private staging, and we confirm by email.
- Only outputs you have agreed to in step 2 are published. Before publication you see exactly what will be published.

## What this is not

This is a procedure, carried out by the project's maintainers. It is not a certified secure facility. If your data needs controls beyond these, say so in step 1, and we will tell you plainly whether we can meet them.
