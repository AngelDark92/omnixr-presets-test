One preset per file. The rules are in `SPEC.md`; CI runs the same validator.

- [ ] The file is `presets/<headset_id>/<id>.json`, and its name matches the preset `id`.
- [ ] A content change increments `revision` by exactly 1 (a new preset starts at 1) and updates `changelog`.
- [ ] `tested_app_version` and `tested_streaming_host` say what you actually tested.
- [ ] The settings hold no personal data, no pairing or authentication data, no hostnames, serials, IP or MAC addresses, and no SSIDs.
- [ ] CI `validate` passes. Locally: `python3 -I tools/validate.py`.
- [ ] I release this preset under the licence in `LICENSE-PRESETS`.
- [ ] Linked edit-request issue, if there is one: #
