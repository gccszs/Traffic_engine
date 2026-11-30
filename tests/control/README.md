# Control regression checks

Run Python generators before each compile; generated test translation units extract the production functions so fixes cannot silently leave stale copies.

- python tests/control/generate_command_test.py; tests/control/run.cmd
- python tests/control/generate_plugin_test.py; tests/control/run_plugin.cmd

Command tests compile the real converter with Boost.JSON and exercise malformed arity/numbers/modes, JSON parsing, quoted paths, valid plugin and case normalization.
Plugin tests compile the real API function bodies against bounded fake network fixtures. They verify index rejection, null routes, valid paths and vehicle-generation epoch boundaries. They do not validate Python embedding, real map loading or concurrent mutation.
Scripts currently target this workspace's VS toolchain and extracted dependencies; consolidate into the shared build/test runner later.
