# Saved security comparison, rules version 1

`rules-v1.json` was saved by the last source revision that used
`component-security-delta-rules-v1` (`de5862c`). It compares two owned bundles
with a versioned framework and its usual links. The older bundle has a service
named `Old`; the newer one has `New` instead.

Under version 1 the framework's links left both changes unresolved. The native
tests check that the document still opens with that result, that saving it again
gives the same bytes, and that the same source evidence now yields a removed
component and an added service.

The bundles hold header-only images and small property lists. Nothing in them
was signed or executed.
