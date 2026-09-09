cmake_minimum_required(VERSION 3.20)
project(EideProject_program_0cf6db9e73d3459dbfcd50e905f4c86f LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
if(MSVC)
    add_compile_options(/utf-8)
endif()

add_executable(${PROJECT_NAME}
    程序集1.cpp
)
