# SPDX-License-Identifier: Apache-2.0
"""Look up runtime and build dependencies over a stable sbomnix graph."""


def dependency_index(rows, edges, uid):
    # Keep every owner of a shared output. The export uses both the runtime
    # output edges and the build-time derivation edges, excluding self.
    outputs, derivations = {}, {}
    for drv in rows:
        identity = getattr(drv, uid)
        for path in drv.outputs:
            outputs.setdefault(path, set()).add(identity)
        derivations.setdefault(drv.store_path, set()).add(identity)

    runtime, build = {}, {}
    for edge in edges:
        if edge.src_path in outputs:
            runtime.setdefault(edge.target_path, set()).update(outputs[edge.src_path])
        if edge.src_path in derivations:
            build.setdefault(edge.target_path, set()).update(derivations[edge.src_path])
    return runtime, build


def dependencies(index, drv, uid):
    runtime, build = index
    result = set(build.get(drv.store_path, ()))
    for output in drv.outputs:
        result.update(runtime.get(output, ()))
    result.discard(getattr(drv, uid))
    return sorted(result)


def unique_vendors(products):
    vendors = {}
    for product, vendor in products:
        # Two or more rows are ambiguous, even if they name the same vendor.
        vendors[product] = None if product in vendors else vendor
    return vendors
