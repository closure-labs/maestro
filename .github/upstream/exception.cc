// SPDX-License-Identifier: Apache-2.0
// Load the consumer after libstdc++ and call the interposer explicitly.
// A plain throw in this process would go directly to libstdc++.
#include <cxxabi.h>
#include <dlfcn.h>
#include <cstdio>
#include <cstring>
#include <new>
#include <stdexcept>
#include <typeinfo>

int main(int argc, char **argv) {
    if (argc != 2)
        return 2;
    auto *library = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!library) {
        std::fprintf(stderr, "%s\n", dlerror());
        return 3;
    }
    using Throw = void (*)(void *, std::type_info *, void (*)(void *));
    auto forward = reinterpret_cast<Throw>(dlsym(library, "__cxa_throw"));
    if (!forward) {
        std::fprintf(stderr, "%s\n", dlerror());
        return 4;
    }
    using Exception = std::runtime_error;
    auto *object = __cxxabiv1::__cxa_allocate_exception(sizeof(Exception));
    new (object) Exception("transitive consumer");
    try {
        forward(object, const_cast<std::type_info *>(&typeid(Exception)),
                [](void *p) { static_cast<Exception *>(p)->~Exception(); });
    } catch (const Exception &e) {
        return std::strcmp(e.what(), "transitive consumer") == 0 ? 0 : 5;
    }
    return 6;
}
