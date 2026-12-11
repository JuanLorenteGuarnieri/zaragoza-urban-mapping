#include "urban/core/types.hpp"

#include <cassert>
#include <type_traits>

int main() {
    static_assert(std::is_default_constructible<urban::Pose3d>::value,
                  "Pose3d must be default constructible");

    urban::Timestamp timestamp{};
    timestamp.monotonic_ns = 42;
    timestamp.clock_domain = "test-clock";

    urban::Pose3d pose{};
    pose.parent_frame = "world";
    pose.child_frame = "camera";

    assert(timestamp.monotonic_ns == 42);
    assert(pose.parent_frame == "world");
    return 0;
}
