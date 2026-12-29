cmake_minimum_required(VERSION 3.16)

if(APPLE AND (NOT CMAKE_CXX_COMPILER OR CMAKE_CXX_COMPILER STREQUAL "g++"))
    find_program(_marlim_cxx NAMES g++-16 g++-15 g++-14 g++-13 g++-12
        HINTS /opt/homebrew/bin /usr/local/bin)
    if(NOT _marlim_cxx)
        message(FATAL_ERROR "No Homebrew GCC found on macOS. Run: brew install gcc")
    endif()
    set(CMAKE_CXX_COMPILER "${_marlim_cxx}" CACHE FILEPATH "C++ compiler" FORCE)
    unset(_marlim_cxx)
endif()

if(APPLE AND (NOT CMAKE_Fortran_COMPILER OR CMAKE_Fortran_COMPILER STREQUAL "gfortran"))
    find_program(_marlim_fc NAMES gfortran-16 gfortran-15 gfortran-14 gfortran-13 gfortran-12
        HINTS /opt/homebrew/bin /usr/local/bin)
    if(NOT _marlim_fc)
        message(FATAL_ERROR "No Homebrew gfortran found on macOS. Run: brew install gcc")
    endif()
    set(CMAKE_Fortran_COMPILER "${_marlim_fc}" CACHE FILEPATH "Fortran compiler" FORCE)
    unset(_marlim_fc)
endif()

# Version: single source of truth is _version.py; re-configure when it changes.
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${CMAKE_SOURCE_DIR}/_version.py")
file(READ "${CMAKE_SOURCE_DIR}/_version.py" _version_py_contents)
string(REGEX MATCH "__version__ = '([^']+)'" _version_match "${_version_py_contents}")
set(MARLIM3_VERSION "${CMAKE_MATCH_1}")
if(NOT MARLIM3_VERSION)
    message(FATAL_ERROR "Could not parse __version__ from _version.py")
endif()

project(Marlim3 VERSION ${MARLIM3_VERSION} LANGUAGES CXX Fortran)

if(UNIX AND NOT APPLE AND CMAKE_Fortran_COMPILER_ID STREQUAL "GNU")
    set(MARLIM_GNU_FORTRAN_RUNTIME_LIBS gfortran)
    execute_process(
        COMMAND "${CMAKE_Fortran_COMPILER}" "-print-file-name=libquadmath.a"
        OUTPUT_VARIABLE MARLIM_QUADMATH_STATIC
        OUTPUT_STRIP_TRAILING_WHITESPACE
    )
    if(IS_ABSOLUTE "${MARLIM_QUADMATH_STATIC}" AND EXISTS "${MARLIM_QUADMATH_STATIC}")
        list(APPEND MARLIM_GNU_FORTRAN_RUNTIME_LIBS quadmath)
    endif()
endif()

option(MARLIM_STATIC_GNU_RUNTIMES "Prefer static GNU runtimes where supported" ON)
option(MARLIM_MINGW_STATIC "Build a fully static executable with MinGW" ON)
set(MARLIM_FORTRAN_LIBS "" CACHE STRING "Additional Fortran runtime libraries to link explicitly")
set(MARLIM_GCC_STATIC_LIB_DIR "" CACHE PATH "Directory containing static GNU runtime libraries for macOS builds")

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(SRC_ROOT ${CMAKE_SOURCE_DIR}/src)

set(SRCDIR  ${SRC_ROOT}/core)
set(FSRCDIR ${SRC_ROOT}/fortran)
set(INCDIR  ${SRC_ROOT}/include)
set(LIBDIR  ${SRC_ROOT}/thirdparty)
set(MODDIR ${CMAKE_BINARY_DIR}/mod)
file(MAKE_DIRECTORY ${MODDIR})
set(CMAKE_Fortran_MODULE_DIRECTORY ${MODDIR})

# Auto-generate versao.h from _version.py.
string(TIMESTAMP MARLIM3_BUILD_DATE "%d/%m/%Y %H:%M:%S")
if(DEFINED ENV{USER})
    set(MARLIM3_BUILD_USER "$ENV{USER}")
elseif(DEFINED ENV{USERNAME})
    set(MARLIM3_BUILD_USER "$ENV{USERNAME}")
else()
    set(MARLIM3_BUILD_USER "unknown")
endif()
configure_file(
    ${INCDIR}/versao.h.in
    ${INCDIR}/versao.h
    @ONLY
)

# Auto-generate translations_data.h from translations.json.
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${CMAKE_SOURCE_DIR}/tools/marlim3/translations.json")
file(READ "${CMAKE_SOURCE_DIR}/tools/marlim3/translations.json" TRANSLATIONS_JSON_CONTENT)
configure_file(
    ${INCDIR}/translations_data.h.in
    ${INCDIR}/translations_data.h
    @ONLY
)

file(GLOB CXX_SOURCES ${SRCDIR}/*.cpp)
set(F90_SOURCES
    ${FSRCDIR}/Constants.f90
    ${FSRCDIR}/DebugFacilities.f90
    ${FSRCDIR}/Newton.f90
    ${FSRCDIR}/PvtSimWAXFileImport.f90
    ${FSRCDIR}/PvtSimCTMFileImport.f90
    ${FSRCDIR}/VLECalculations.f90
    ${FSRCDIR}/BlackOilModels.f90
    ${FSRCDIR}/PhaseProperties.f90
    ${FSRCDIR}/Obsoletes.f90
    ${FSRCDIR}/FlashExtras.f90
    ${FSRCDIR}/BlackOilFromCompositional.f90
    ${FSRCDIR}/MarlimComposicional.f90
    ${FSRCDIR}/ViscosityCalculationModule.f90
)

# Remove implicit dynamic Fortran runtimes before target creation to preserve static links.
if(MARLIM_STATIC_GNU_RUNTIMES
        AND CMAKE_CXX_COMPILER_ID STREQUAL "GNU"
        AND CMAKE_Fortran_COMPILER_ID STREQUAL "GNU")
    if(UNIX AND NOT APPLE)
        set(MARLIM_LINUX_STATIC_RUNTIMES ON)
        set(MARLIM_MACOS_STATIC_RUNTIMES OFF)
        list(REMOVE_ITEM CMAKE_Fortran_IMPLICIT_LINK_LIBRARIES gfortran quadmath)
    elseif(APPLE)
        set(MARLIM_LINUX_STATIC_RUNTIMES OFF)
        set(MARLIM_MACOS_STATIC_RUNTIMES ON)
        list(REMOVE_ITEM CMAKE_Fortran_IMPLICIT_LINK_LIBRARIES gfortran quadmath)
    else()
        set(MARLIM_LINUX_STATIC_RUNTIMES OFF)
        set(MARLIM_MACOS_STATIC_RUNTIMES OFF)
    endif()
else()
    set(MARLIM_LINUX_STATIC_RUNTIMES OFF)
    set(MARLIM_MACOS_STATIC_RUNTIMES OFF)
endif()

if(APPLE AND CMAKE_CXX_COMPILER_ID STREQUAL "AppleClang")
    message(FATAL_ERROR
        "macOS portable builds require GNU g++/gfortran. "
        "Set CXX=g++-<version> and FC=gfortran-<version> before configuring.")
endif()

add_executable(Marlim3 ${CXX_SOURCES} ${F90_SOURCES})

target_include_directories(Marlim3 PRIVATE
    ${INCDIR}
    ${LIBDIR}
    ${MODDIR}
)

target_compile_options(Marlim3 PRIVATE
    $<$<COMPILE_LANG_AND_ID:CXX,GNU,Clang,AppleClang>:-Wall>
    $<$<COMPILE_LANG_AND_ID:CXX,GNU>:-fmessage-length=0>
    $<$<COMPILE_LANG_AND_ID:Fortran,GNU>:-fmax-errors=3>
    $<$<COMPILE_LANG_AND_ID:Fortran,GNU>:-ffree-line-length-none>
    $<$<AND:$<CONFIG:Release>,$<COMPILE_LANG_AND_ID:CXX,GNU,Clang,AppleClang>>:-ffp-contract=off>
    $<$<AND:$<CONFIG:Release>,$<COMPILE_LANG_AND_ID:CXX,GNU,Clang,AppleClang>>:-funroll-loops>
    $<$<AND:$<CONFIG:Debug>,$<COMPILE_LANG_AND_ID:CXX,GNU,Clang,AppleClang>>:-O0>
    $<$<AND:$<CONFIG:Debug>,$<COMPILE_LANG_AND_ID:CXX,GNU,Clang,AppleClang>>:-g3>
    $<$<AND:$<CONFIG:Debug>,$<COMPILE_LANG_AND_ID:Fortran,GNU>>:-O0>
    $<$<AND:$<CONFIG:Debug>,$<COMPILE_LANG_AND_ID:Fortran,GNU>>:-g3>
)

# MinGW uses compile-only -fopenmp so -static can select libgomp.a instead of libgomp.dll.a.
if(MARLIM_STATIC_GNU_RUNTIMES AND MINGW AND CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
    set(MARLIM_MINGW_STATIC_RUNTIMES ON)
else()
    set(MARLIM_MINGW_STATIC_RUNTIMES OFF)
endif()

find_package(OpenMP REQUIRED COMPONENTS CXX)
if(MARLIM_LINUX_STATIC_RUNTIMES OR MARLIM_MACOS_STATIC_RUNTIMES OR MARLIM_MINGW_STATIC_RUNTIMES)
    # Static-runtime paths use compile-only OpenMP; libgomp is linked explicitly below.
    target_compile_options(Marlim3 PRIVATE -fopenmp)
else()
    target_link_libraries(Marlim3 PRIVATE OpenMP::OpenMP_CXX)
endif()

# Static GNU runtimes keep Linux binaries independent from host compiler modules.
if(MARLIM_LINUX_STATIC_RUNTIMES)
    # Link GNU runtimes statically; keep pthread/dl dynamic for static libgomp dependencies.
    target_link_options(Marlim3 PRIVATE -static-libgcc -static-libstdc++)
    target_link_libraries(Marlim3 PRIVATE
        -Wl,-Bstatic ${MARLIM_GNU_FORTRAN_RUNTIME_LIBS} gomp -Wl,-Bdynamic
        -Wl,--push-state,-Bdynamic pthread dl -Wl,--pop-state)

elseif(MARLIM_MACOS_STATIC_RUNTIMES)
    function(marlim_find_gcc_static_library output_var library_name)
        if(MARLIM_GCC_STATIC_LIB_DIR)
            set(_candidate "${MARLIM_GCC_STATIC_LIB_DIR}/${library_name}")
        else()
            execute_process(
                COMMAND "${CMAKE_CXX_COMPILER}" "-print-file-name=${library_name}"
                OUTPUT_VARIABLE _candidate
                OUTPUT_STRIP_TRAILING_WHITESPACE
            )
        endif()

        if(NOT IS_ABSOLUTE "${_candidate}" OR NOT EXISTS "${_candidate}")
            message(FATAL_ERROR
                "Could not find static GNU runtime ${library_name}. "
                "Set MARLIM_GCC_STATIC_LIB_DIR to the directory containing GCC .a libraries.")
        endif()

        set(${output_var} "${_candidate}" PARENT_SCOPE)
    endfunction()

    marlim_find_gcc_static_library(MARLIM_LIBGOMP_STATIC libgomp.a)
    marlim_find_gcc_static_library(MARLIM_LIBGFORTRAN_STATIC libgfortran.a)
    marlim_find_gcc_static_library(MARLIM_LIBQUADMATH_STATIC libquadmath.a)
    get_filename_component(MARLIM_LIBGOMP_STATIC_REAL "${MARLIM_LIBGOMP_STATIC}" REALPATH)
    get_filename_component(MARLIM_GCC_RUNTIME_DIR "${MARLIM_LIBGOMP_STATIC_REAL}" DIRECTORY)
    execute_process(
        COMMAND "${CMAKE_CXX_COMPILER}" -dumpmachine
        OUTPUT_VARIABLE MARLIM_GCC_MACHINE
        OUTPUT_STRIP_TRAILING_WHITESPACE
    )
    execute_process(
        COMMAND "${CMAKE_CXX_COMPILER}" -dumpversion
        OUTPUT_VARIABLE MARLIM_GCC_MAJOR_VERSION
        OUTPUT_STRIP_TRAILING_WHITESPACE
    )

    target_link_options(Marlim3 PRIVATE -static-libgcc -static-libstdc++)
    target_link_libraries(Marlim3 PRIVATE
        "${MARLIM_LIBGOMP_STATIC}"
        "${MARLIM_LIBGFORTRAN_STATIC}"
        "${MARLIM_LIBQUADMATH_STATIC}")
    foreach(MARLIM_MACOS_RPATH IN ITEMS
            "@loader_path"
            "${MARLIM_GCC_RUNTIME_DIR}/gcc/${MARLIM_GCC_MACHINE}/${MARLIM_GCC_MAJOR_VERSION}"
            "${MARLIM_GCC_RUNTIME_DIR}/gcc"
            "${MARLIM_GCC_RUNTIME_DIR}")
        add_custom_command(TARGET Marlim3 POST_BUILD
            COMMAND /bin/sh -c "install_name_tool -delete_rpath '${MARLIM_MACOS_RPATH}' '$<TARGET_FILE:Marlim3>' 2>/dev/null || true"
            VERBATIM)
    endforeach()

elseif(MARLIM_STATIC_GNU_RUNTIMES AND MINGW
        AND CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
    target_link_options(Marlim3 PRIVATE -static-libgcc -static-libstdc++)
    if(MARLIM_MINGW_STATIC)
        target_link_options(Marlim3 PRIVATE -static)
    endif()
    # Link libgomp/winpthread explicitly so MinGW static builds do not import their DLLs.
    target_link_libraries(Marlim3 PRIVATE gomp pthread)
    if(CMAKE_Fortran_COMPILER_ID STREQUAL "GNU")
        target_link_libraries(Marlim3 PRIVATE gfortran quadmath)
    endif()

elseif(UNIX AND NOT APPLE AND CMAKE_Fortran_COMPILER_ID STREQUAL "GNU")
    target_link_libraries(Marlim3 PRIVATE ${MARLIM_GNU_FORTRAN_RUNTIME_LIBS})
endif()

if(MARLIM_FORTRAN_LIBS)
    target_link_libraries(Marlim3 PRIVATE ${MARLIM_FORTRAN_LIBS})
endif()

# The optional TUFFP model library is loaded at runtime (dlopen on Unix).
if(CMAKE_DL_LIBS)
    target_link_libraries(Marlim3 PRIVATE ${CMAKE_DL_LIBS})
endif()

set_source_files_properties(${FSRCDIR}/Newton.f90            PROPERTIES OBJECT_DEPENDS ${FSRCDIR}/Constants.f90)
set_source_files_properties(${FSRCDIR}/PvtSimCTMFileImport.f90 PROPERTIES OBJECT_DEPENDS ${FSRCDIR}/Constants.f90)
set_source_files_properties(${FSRCDIR}/PvtSimWAXFileImport.f90 PROPERTIES OBJECT_DEPENDS ${FSRCDIR}/Constants.f90)
set_source_files_properties(${FSRCDIR}/VLECalculations.f90   PROPERTIES OBJECT_DEPENDS ${FSRCDIR}/Constants.f90)
set_source_files_properties(${FSRCDIR}/BlackOilModels.f90    PROPERTIES OBJECT_DEPENDS ${FSRCDIR}/Constants.f90)
set_source_files_properties(${FSRCDIR}/ViscosityCalculationModule.f90 PROPERTIES OBJECT_DEPENDS ${FSRCDIR}/Constants.f90)
set_source_files_properties(${FSRCDIR}/PhaseProperties.f90   PROPERTIES OBJECT_DEPENDS "${FSRCDIR}/VLECalculations.f90;${FSRCDIR}/Constants.f90")
set_source_files_properties(${FSRCDIR}/FlashExtras.f90       PROPERTIES OBJECT_DEPENDS "${FSRCDIR}/VLECalculations.f90;${FSRCDIR}/Newton.f90;${FSRCDIR}/DebugFacilities.f90")
set_source_files_properties(${FSRCDIR}/BlackOilFromCompositional.f90 PROPERTIES OBJECT_DEPENDS "${FSRCDIR}/VLECalculations.f90;${FSRCDIR}/PhaseProperties.f90;${FSRCDIR}/FlashExtras.f90")
set_source_files_properties(${FSRCDIR}/MarlimComposicional.f90 PROPERTIES OBJECT_DEPENDS "${FSRCDIR}/VLECalculations.f90;${FSRCDIR}/PvtSimCTMFileImport.f90;${FSRCDIR}/PhaseProperties.f90;${FSRCDIR}/BlackOilFromCompositional.f90;${FSRCDIR}/FlashExtras.f90;${FSRCDIR}/PvtSimWAXFileImport.f90")

set_target_properties(Marlim3 PROPERTIES RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
if(APPLE)
    set_target_properties(Marlim3 PROPERTIES
        SKIP_BUILD_RPATH TRUE
        INSTALL_RPATH "")
endif()

# Copy executable into the Python package directory after each build.
add_custom_command(TARGET Marlim3 POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        $<TARGET_FILE:Marlim3>
        ${CMAKE_SOURCE_DIR}/tools/marlim3/$<TARGET_FILE_NAME:Marlim3>
    COMMENT "Copying Marlim3 executable to tools/marlim3/ package directory"
)

install(TARGETS Marlim3 DESTINATION bin)

# ------------------------------------------------------------------------------
# Optional C++ unit tests
#
# Disabled by default so the engine build and the release workflow are
# unaffected. Enable explicitly:
#     cmake -S . -B build -DMARLIM_BUILD_TESTS=ON
#     cmake --build build --target test_friction_factor
#     ctest --test-dir build --output-on-failure
# ------------------------------------------------------------------------------
option(MARLIM_BUILD_TESTS "Build the C++ unit tests" OFF)

if(MARLIM_BUILD_TESTS)
    enable_testing()

    add_executable(test_transient_temperature_update
        ${CMAKE_SOURCE_DIR}/tools/tests/cpp/test_transient_temperature_update.cpp
    )
    target_include_directories(test_transient_temperature_update PRIVATE ${INCDIR})
    add_test(NAME transient_temperature_update COMMAND test_transient_temperature_update)

    add_executable(test_transient_kinetic_boundary
        ${CMAKE_SOURCE_DIR}/tools/tests/cpp/test_transient_kinetic_boundary.cpp)
    target_include_directories(test_transient_kinetic_boundary PRIVATE ${INCDIR})
    add_test(NAME transient_kinetic_boundary COMMAND test_transient_kinetic_boundary)

    add_executable(test_inlet_boundary_initialization
        ${CMAKE_SOURCE_DIR}/tools/tests/cpp/test_inlet_boundary_initialization.cpp
    )
    target_include_directories(test_inlet_boundary_initialization PRIVATE
        ${INCDIR}
        ${LIBDIR}
    )
    add_test(NAME inlet_boundary_initialization
        COMMAND test_inlet_boundary_initialization)

    # Reuse the engine sources without the entry point, so the test binary can
    # define its own main().
    set(MARLIM_TEST_CXX_SOURCES ${CXX_SOURCES})
    list(REMOVE_ITEM MARLIM_TEST_CXX_SOURCES ${SRCDIR}/Num4Main.cpp)

    add_executable(test_friction_factor
        ${CMAKE_SOURCE_DIR}/tools/tests/cpp/test_friction_factor.cpp
        ${MARLIM_TEST_CXX_SOURCES}
        ${F90_SOURCES}
    )

    target_include_directories(test_friction_factor PRIVATE
        ${INCDIR}
        ${LIBDIR}
        ${MODDIR}
    )

    if(OpenMP_CXX_FOUND)
        target_link_libraries(test_friction_factor PRIVATE OpenMP::OpenMP_CXX)
    endif()

    if(UNIX AND NOT APPLE AND CMAKE_Fortran_COMPILER_ID STREQUAL "GNU")
        target_link_libraries(test_friction_factor PRIVATE ${MARLIM_GNU_FORTRAN_RUNTIME_LIBS})
    endif()

    if(MARLIM_FORTRAN_LIBS)
        target_link_libraries(test_friction_factor PRIVATE ${MARLIM_FORTRAN_LIBS})
    endif()

    if(CMAKE_DL_LIBS)
        target_link_libraries(test_friction_factor PRIVATE ${CMAKE_DL_LIBS})
    endif()

    set_target_properties(test_friction_factor PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})

    add_test(NAME friction_factor COMMAND test_friction_factor)
    add_executable(test_upstream_numerics
        ${CMAKE_SOURCE_DIR}/tools/tests/cpp/test_upstream_numerics.cpp
        ${SRCDIR}/Bcsm2.cpp
    )
    target_include_directories(test_upstream_numerics PRIVATE ${INCDIR} ${LIBDIR})
    add_test(NAME upstream_numerics COMMAND test_upstream_numerics)

    # Multi-stage ESP regressions on the public MultiESP demo. The engine's C++ sources, without the entry point,
    # go into a static library, so the linker takes only what the test uses. The Fortran sources are compiled here
    # with a module directory of their own, so a parallel build never renames the module files of another target.
    set(MARLIM_ESP_TEST_SOURCES ${CXX_SOURCES})
    list(REMOVE_ITEM MARLIM_ESP_TEST_SOURCES ${SRCDIR}/Num4Main.cpp)
    add_library(marlim_engine_test_library STATIC ${MARLIM_ESP_TEST_SOURCES})
    target_include_directories(marlim_engine_test_library PUBLIC
        ${INCDIR}
        ${LIBDIR}
    )
    if(OpenMP_CXX_FOUND)
        target_link_libraries(marlim_engine_test_library PUBLIC OpenMP::OpenMP_CXX)
    endif()
    add_executable(test_multi_esp_power
        ${CMAKE_SOURCE_DIR}/tools/tests/cpp/test_multi_esp_power.cpp
        ${F90_SOURCES}
    )
    target_compile_options(test_multi_esp_power PRIVATE
        $<$<COMPILE_LANG_AND_ID:Fortran,GNU>:-ffree-line-length-none>)
    target_link_libraries(test_multi_esp_power PRIVATE marlim_engine_test_library)
    if(MARLIM_MACOS_STATIC_RUNTIMES)
        # The macOS build drops gfortran and quadmath from the implicit Fortran link libraries, so the test links the
        # same static GNU runtimes as Marlim3.
        target_link_options(test_multi_esp_power PRIVATE -static-libgcc -static-libstdc++)
        target_link_libraries(test_multi_esp_power PRIVATE
            "${MARLIM_LIBGOMP_STATIC}"
            "${MARLIM_LIBGFORTRAN_STATIC}"
            "${MARLIM_LIBQUADMATH_STATIC}")
    elseif(UNIX AND NOT APPLE AND CMAKE_Fortran_COMPILER_ID STREQUAL "GNU")
        target_link_libraries(test_multi_esp_power PRIVATE ${MARLIM_GNU_FORTRAN_RUNTIME_LIBS})
    endif()
    if(MARLIM_FORTRAN_LIBS)
        target_link_libraries(test_multi_esp_power PRIVATE ${MARLIM_FORTRAN_LIBS})
    endif()
    if(CMAKE_DL_LIBS)
        target_link_libraries(test_multi_esp_power PRIVATE ${CMAKE_DL_LIBS})
    endif()
    file(MAKE_DIRECTORY ${MODDIR}/test_multi_esp_power)
    set_target_properties(test_multi_esp_power PROPERTIES
        Fortran_MODULE_DIRECTORY ${MODDIR}/test_multi_esp_power
        RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
    foreach(scenario IN ITEMS repeated_marches_without_motor_heat repeated_marches_with_motor_heat
            copy_constructor_keeps_power assignment_keeps_power)
        add_test(NAME multi_esp_power_${scenario}
            COMMAND test_multi_esp_power ${CMAKE_SOURCE_DIR}/demos/MultiESP
                ${CMAKE_BINARY_DIR}/test_runs/multi_esp_power ${scenario})
        set_tests_properties(multi_esp_power_${scenario} PROPERTIES TIMEOUT 300)
    endforeach()

    # TUFFP adapter test: skipped (exit code 77) when the external TUFFP library
    # is not available (see MARLIM3_TUFFP_LIB).
    add_executable(test_tuffp_runtime_binding
        ${CMAKE_SOURCE_DIR}/tools/tests/cpp/test_tuffp_runtime_binding.cpp
        ${SRCDIR}/tuffp_runtime_binding.cpp
    )
    target_include_directories(test_tuffp_runtime_binding PRIVATE ${INCDIR})
    if(CMAKE_DL_LIBS)
        target_link_libraries(test_tuffp_runtime_binding PRIVATE ${CMAKE_DL_LIBS})
    endif()
    find_package(Threads)
    if(Threads_FOUND)
        target_link_libraries(test_tuffp_runtime_binding PRIVATE Threads::Threads)
    endif()
    set_target_properties(test_tuffp_runtime_binding PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR})
    add_test(NAME tuffp_runtime_binding COMMAND test_tuffp_runtime_binding)
    set_tests_properties(tuffp_runtime_binding PROPERTIES SKIP_RETURN_CODE 77)
endif()
