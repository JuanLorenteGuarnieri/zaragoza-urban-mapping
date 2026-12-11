cmake_minimum_required(VERSION 3.20)
project(ZaragozaUrbanMapping VERSION 0.4.0 LANGUAGES CXX)

option(URBAN_BUILD_TESTS "Build urban_core unit tests" ON)
option(URBAN_ENABLE_PROJ "Use PROJ for coordinate transformations when installed" ON)

add_library(urban_core STATIC
    libs/urban_core/src/keyframe_policy.cpp
    libs/urban_core/src/tile_scheme.cpp
    libs/urban_core/src/coordinate_transform.cpp
)
target_include_directories(urban_core PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/libs/urban_core/include>
)
target_compile_features(urban_core PUBLIC cxx_std_17)

if(URBAN_ENABLE_PROJ)
    find_package(PROJ QUIET CONFIG)
endif()
if(PROJ_FOUND)
    target_link_libraries(urban_core PUBLIC PROJ::proj)
    target_compile_definitions(urban_core PUBLIC URBAN_WITH_PROJ=1)
    message(STATUS "PROJ support enabled: ${PROJ_VERSION}")
else()
    target_compile_definitions(urban_core PUBLIC URBAN_WITH_PROJ=0)
    message(STATUS "PROJ not found; coordinate transforms will fail explicitly at runtime")
endif()

add_executable(urban_mapper_cpp apps/desktop/urban-mapper/src/main.cpp)
target_link_libraries(urban_mapper_cpp PRIVATE urban_core)

if(MSVC)
    target_compile_options(urban_core PRIVATE /W4 /permissive-)
    target_compile_options(urban_mapper_cpp PRIVATE /W4 /permissive-)
else()
    target_compile_options(urban_core PRIVATE -Wall -Wextra -Wpedantic)
    target_compile_options(urban_mapper_cpp PRIVATE -Wall -Wextra -Wpedantic)
endif()

if(URBAN_BUILD_TESTS)
    enable_testing()
    add_executable(urban_core_tests tests/cpp/core_tests.cpp)
    target_link_libraries(urban_core_tests PRIVATE urban_core)
    add_test(NAME urban_core_tests COMMAND urban_core_tests)
endif()
