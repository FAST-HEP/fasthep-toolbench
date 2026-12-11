# Shared helpers

Small helpers that other FAST-HEP packages use instead of keeping their own copies. They import
only the standard library and know no Flow concept, so a package can depend on them without
pulling in the rest of the workflow stack.

## Strict JSON and atomic writes

`fasthep_toolbench.jsonio` stores products that must read back unchanged. A value is written only
if reading the text back gives the same value: tuples, non-string keys, `NaN` and infinity are
refused instead of being converted, and nothing is written when a value is refused.

```python
from fasthep_toolbench.jsonio import StrictJsonError, read_json, write_json_atomic

write_json_atomic("cutflow.json", {"cuts": [1, 2, 3]}, who="cutflow of Zmumu")
cutflow = read_json("cutflow.json", what="cutflow")

try:
    write_json_atomic("cutflow.json", {"cuts": (1, 2, 3)}, who="cutflow of Zmumu")
except StrictJsonError as error:
    print(error)  # cutflow of Zmumu: JSON would change this value (...)
```

The rules:

- `who` names what is being stored (the kind and producer of a product, say). It leads every
  error, so a failure in a long run says which product it was. The helpers do not interpret it.
- `NaN` and infinity are always refused (`allow_nan=False`). Keys keep their order: the text is
  not sorted, because sorting would reorder metadata while claiming it is unchanged.
- Error text is bounded: a refused value is shown cut at 200 characters.
- `write_json_atomic` and `atomic_write_bytes` write to a temporary file in the target directory,
  flush it to disk and rename it over the target, so a reader never sees a partial file. The file
  gets the permissions a plain write would give (not the private ones of a temporary file).
- `atomic_write_bytes(..., replace=False)` never overwrites: it hard-links the finished file to
  the target and returns `False` if the target exists, so concurrent writers cannot replace each
  other.
- `StrictJsonError` is a `ValueError`. `read_json` raises it for a file that is not valid JSON.

```{eval-rst}
.. automodule:: fasthep_toolbench.jsonio
   :members: strict_json_text, write_json_atomic, atomic_write_bytes, read_json, StrictJsonError
```

## Hashing files

`fasthep_toolbench.misc.file_sha256` is the one place to hash a file. The file is read in chunks,
never into memory at once, and errors from opening it (missing file, directory, permissions) are
raised unchanged. `file_fingerprint` returns the digest and the size in bytes from one open file.
Packages do not keep their own copies.

```python
from fasthep_toolbench.misc import file_fingerprint, file_sha256

digest = file_sha256("environment.lock")
digest, size = file_fingerprint("environment.lock")
```

```{eval-rst}
.. autofunction:: fasthep_toolbench.misc.file_sha256
.. autofunction:: fasthep_toolbench.misc.file_fingerprint
```
