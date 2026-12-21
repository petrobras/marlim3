/*!
 * \file valvulaCalibrada.cpp
 * \brief Pressure-calibrated (IPO) gas lift valve model of the Marlim3-GLV fork.
 */
#include "valvulaCalibrada.h"

#include <cmath>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

namespace {

const double PATM_PSI = 14.6959488;      // psi
const double RANKINE = 459.67;           // F to R
const double POL_M = 0.0254;             // m per inch
const double FOLGA_ESFERA = 0.062 * POL_M;  // ball larger than port, m (Decker 2018, SPE PO 189450, p. 336)

// Winkler and Eads (1989), Eqs. 2 and 3: slope M (psi/F) of the 60 F base pressure PB (psia).
struct CoefWE {
    double a, b, c;
};
const CoefWE WE_BAIXA = {-0.00226, 0.001934, 3.054e-7};  // PB < 1238 psia
const CoefWE WE_ALTA = {-0.267, 0.002298, 1.84e-7};      // PB 1238 to 3000 psia
const double WE_LIMITE = 1238.0;                         // psia

double inclinacaoWE(double pb60) {
    const CoefWE& k = (pb60 < WE_LIMITE) ? WE_BAIXA : WE_ALTA;
    return k.a + k.b * pb60 + k.c * pb60 * pb60;
}

// Solves PB60 + M(PB60) d = p for PB60 with one set of coefficients (d = Tcal - 60 F).
// Written as 2 (p - a d) / [(1 + b d) + sqrt((1 + b d)^2 + 4 c d (p - a d))],
// which is the root near p and stays finite when d = 0.
double baseWE(const CoefWE& k, double p, double d) {
    double q = 1.0 + k.b * d;
    double r = p - k.a * d;
    double disc = q * q + 4.0 * k.c * d * r;
    if (disc < 0.0)
        disc = 0.0;
    return 2.0 * r / (q + std::sqrt(disc));
}

// 60 F base pressure (psia) of a dome that reads pabs (psia) at tcal (F).
double pressaoBase60WE(double pabs, double tcal) {
    double d = tcal - 60.0;
    double pb = baseWE(WE_BAIXA, pabs, d);
    if (pb >= WE_LIMITE)
        pb = baseWE(WE_ALTA, pabs, d);
    return pb;
}

}  // namespace

double diametroEsferaVGL(const ParamValvulaCalibrada& v) {
    return (v.desfera > 0.0) ? v.desfera : v.dporta + FOLGA_ESFERA;
}

double pressaoDomoCalibracaoVGL(const ParamValvulaCalibrada& v) {
    return v.pcal * (1.0 - v.razao);
}

double pressaoDomoVGL(const ParamValvulaCalibrada& v, double tempF) {
    double pbcal = pressaoDomoCalibracaoVGL(v);
    switch (v.modeloTemp) {
        case MODELO_TEMP_WINKLER_EADS: {
            double pb60 = pressaoBase60WE(pbcal + PATM_PSI, v.tcal);
            return pb60 + inclinacaoWE(pb60) * (tempF - 60.0) - PATM_PSI;
        }
        case MODELO_TEMP_LINEAR:
            return pbcal + v.incTemp * (tempF - v.tcal);
        case MODELO_TEMP_ORIGINAL:
        default: {
            // Same model as the original Marlim3 code, with the calibration
            // temperature read in F as documented and 459.67 in place of 460.67.
            double pb80 = (pbcal + PATM_PSI) * (80.0 + RANKINE) / (v.tcal + RANKINE) - PATM_PSI;
            return pb80 * (1.0 + 0.00215 * (tempF - 80.0));
        }
    }
}

double taxaCargaVGL(const ParamValvulaCalibrada& v, double tempF) {
    double pd = (v.baseTaxaCarga == BASE_TAXA_VALVULA) ? pressaoDomoVGL(v, tempF)
                                                       : pressaoDomoCalibracaoVGL(v);
    double lr = v.taxaCarga + v.incTaxaCarga * pd;
    // The input check requires taxaCarga > 0 and incTaxaCarga >= 0, so this
    // only guards against a negative dome pressure.
    if (lr <= 0.0)
        lr = v.taxaCarga;
    return lr;
}

double cursoHasteVGL(const ParamValvulaCalibrada& v, double pvo, double pt, double tempF) {
    // Force balance on the bellows divided by the bellows area:
    // (pvo - pd) Ab - (pvo - pt) Ap = LR Ab x  ->  x = [(pvo - pd) - R (pvo - pt)] / LR
    double pd = pressaoDomoVGL(v, tempF);
    return ((pvo - pd) - v.razao * (pvo - pt)) / taxaCargaVGL(v, tempF);
}

double areaFrustoVGL(double dporta, double desfera, double xm) {
    double ap = M_PI * dporta * dporta / 4.0;
    if (xm <= 0.0)
        return 0.0;
    double rp = 0.5 * dporta;
    double rb = 0.5 * desfera;
    double h0 = (rb > rp) ? std::sqrt(rb * rb - rp * rp) : 0.0;  // ball center above the seat when closed
    double area = M_PI * rp * xm * (xm + 2.0 * h0) / std::sqrt((xm + h0) * (xm + h0) + rp * rp);
    return (area > ap) ? ap : area;
}

double aberturaVGLCalibrada(const ParamValvulaCalibrada& v, double pvo, double pt, double tempF) {
    double x = cursoHasteVGL(v, pvo, pt, tempF);
    if (x <= 0.0)
        return 0.0;
    double ap = M_PI * v.dporta * v.dporta / 4.0;
    return areaFrustoVGL(v.dporta, diametroEsferaVGL(v), x * POL_M) / ap;
}
