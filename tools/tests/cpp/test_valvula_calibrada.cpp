// ==============================================================================
// test_valvula_calibrada.cpp
// Unit test for the pressure-calibrated (IPO) gas lift valve of the Marlim3-GLV
// fork (src/core/valvulaCalibrada.cpp).
//
// Expected values were worked out by hand, independently of the code, for a
// 1.5 in valve with a 12/64 in port, R = 0.038, and a test rack opening
// pressure of 1,035 psig at 60 F (dome pressure 995.67 psig).
//
// Build (opt-in; the default engine build is unaffected):
//     cmake -S . -B build -DMARLIM_BUILD_TESTS=ON
//     cmake --build build --target test_valvula_calibrada
//     ctest --test-dir build --output-on-failure
// ==============================================================================
#include "valvulaCalibrada.h"

#include <cmath>
#include <cstdio>

namespace {

int falhas = 0;

void confere(const char* nome, double obtido, double esperado, double tol) {
    bool ok = std::fabs(obtido - esperado) <= tol;
    std::printf("%-48s %s  got %.10g  expected %.10g\n", nome, ok ? "ok  " : "FAIL", obtido, esperado);
    if (!ok)
        ++falhas;
}

ParamValvulaCalibrada valvulaBase() {
    ParamValvulaCalibrada v;
    v.pcal = 1035.0;
    v.tcal = 60.0;
    v.razao = 0.038;
    v.dporta = 0.1875 * 0.0254;
    v.desfera = 0.0;  // default: port + 0.062 in
    v.taxaCarga = 500.0;
    v.incTaxaCarga = 0.0;
    v.baseTaxaCarga = BASE_TAXA_CALIBRACAO;
    v.modeloTemp = MODELO_TEMP_LINEAR;
    v.incTemp = 0.0;
    return v;
}

}  // namespace

int main() {
    ParamValvulaCalibrada v = valvulaBase();

    // Dome pressure at the calibration temperature
    confere("dome pressure at 60 F, psig", pressaoDomoCalibracaoVGL(v), 995.67, 1e-9);
    confere("default ball diameter, in", diametroEsferaVGL(v) / 0.0254, 0.2495, 1e-12);

    // Stem travel and open fraction: pvo 1,020 psig, pt 600 psig, 60 F.
    // x = [(1020 - 995.67) - 0.038 (1020 - 600)] / 500 = 0.01674 in.
    // Frustum area / port area = 0.2374368 (the original code gave 1.0, fully open).
    confere("stem travel, in", cursoHasteVGL(v, 1020.0, 600.0, 60.0), 0.01674, 1e-12);
    confere("open fraction", aberturaVGLCalibrada(v, 1020.0, 600.0, 60.0), 0.23743679033582787, 1e-9);

    // Closed valve: travel is negative, so the open fraction is zero, never negative.
    confere("closed valve open fraction", aberturaVGLCalibrada(v, 1000.0, 600.0, 60.0), 0.0, 0.0);

    // Large travel: the frustum area is capped at the port area.
    confere("fully open fraction", aberturaVGLCalibrada(v, 1500.0, 600.0, 60.0), 1.0, 1e-12);

    // Temperature models at 200 F
    v.modeloTemp = MODELO_TEMP_ORIGINAL;
    confere("original model at 200 F, psig", pressaoDomoVGL(v, 200.0), 1301.4700714453559, 1e-8);
    v.modeloTemp = MODELO_TEMP_WINKLER_EADS;
    confere("Winkler-Eads at 200 F, psig", pressaoDomoVGL(v, 200.0), 1312.5672915668317, 1e-8);
    confere("Winkler-Eads at 60 F returns calibration", pressaoDomoVGL(v, 60.0), 995.67, 1e-9);

    // Winkler-Eads with an 80 F test rack (base pressure found by bisection by hand)
    v.tcal = 80.0;
    confere("Winkler-Eads, tcal 80 F, at 200 F, psig", pressaoDomoVGL(v, 200.0), 1254.1746882588166, 1e-6);
    confere("Winkler-Eads, tcal 80 F, at 80 F, psig", pressaoDomoVGL(v, 80.0), 995.67, 1e-6);
    v.tcal = 60.0;

    // Winkler-Eads high-pressure branch (base above 1,238 psia)
    v.pcal = 1400.0;
    confere("Winkler-Eads high branch at 250 F, psig", pressaoDomoVGL(v, 250.0), 1955.3307069672703, 1e-8);
    v.pcal = 1035.0;

    // Linear model, 3.3 psi/F from 60 F to 210 F
    v.modeloTemp = MODELO_TEMP_LINEAR;
    v.incTemp = 3.3;
    confere("linear model at 210 F, psig", pressaoDomoVGL(v, 210.0), 1490.67, 1e-9);

    // Load rate line 300 + 0.2 x dome pressure, at both bases; pvo 1,600 psig, pt 700 psig, 210 F
    v.taxaCarga = 300.0;
    v.incTaxaCarga = 0.2;
    v.baseTaxaCarga = BASE_TAXA_CALIBRACAO;
    confere("load rate at calibration dome, psi/in", taxaCargaVGL(v, 210.0), 499.134, 1e-9);
    confere("travel, load rate at calibration, in", cursoHasteVGL(v, 1600.0, 700.0, 210.0), 0.15052070185561392, 1e-9);
    v.baseTaxaCarga = BASE_TAXA_VALVULA;
    confere("load rate at valve dome, psi/in", taxaCargaVGL(v, 210.0), 598.134, 1e-9);
    confere("travel, load rate at valve temp, in", cursoHasteVGL(v, 1600.0, 700.0, 210.0), 0.12560730538641843, 1e-9);

    std::printf("%s: %d failure(s)\n", falhas ? "FAILED" : "PASSED", falhas);
    return falhas ? 1 : 0;
}
