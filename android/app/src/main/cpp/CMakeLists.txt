cmake_minimum_required(VERSION 3.22.1)
project(sonic_adventure_android C CXX)
add_library(main SHARED stub_main.c)
target_link_libraries(main PRIVATE android log)
