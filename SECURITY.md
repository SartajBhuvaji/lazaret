# Security policy

Lazaret is a security gate, so a way to get a model past it is a vulnerability.

Report privately through
[GitHub security advisories](https://github.com/SartajBhuvaji/lazaret/security/advisories/new),
not a public issue. Include the Lazaret version and a description of the file or repo that gets
through. Do not attach live malware; describe how to build a harmless sample instead.

## Verifying a release

Every file on PyPI is published with trusted publishing and carries a PEP 740 attestation that
ties it to this repository's release workflow. PyPI shows it under "Provenance" on each file's
page, and the `pypi-attestations` tool can check it:

```bash
pip install pypi-attestations
pypi-attestations verify pypi --repository https://github.com/SartajBhuvaji/lazaret \
    pypi:lazaret_ml-<version>-py3-none-any.whl
```
