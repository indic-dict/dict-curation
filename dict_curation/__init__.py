"""Dictionary curation package (Rust core in `dict_curation._core`, Python shell)."""

from collections import namedtuple

Definition = namedtuple(typename="Definition", field_names=["headwords_tuple", "meaning"])
