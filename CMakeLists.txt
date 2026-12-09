cmake_minimum_required(VERSION 3.20)
project(network_sim LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 17)
enable_testing()
add_executable(trace_table_test native/trace_table_test.cpp)
add_test(NAME trace_boundaries COMMAND trace_table_test)

add_executable(interference_test native/interference_test.cpp)
add_test(NAME interference_models COMMAND interference_test)

add_executable(beam_test native/beam_test.cpp)
add_test(NAME beam_models COMMAND beam_test)
