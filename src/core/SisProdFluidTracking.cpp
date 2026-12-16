#include "SisProdFluidTracking.h"
#include "SisProdFluidTrackingInternal.h"

#include "Leitura.h"
#include "SisProdConstants.h"
#include "celula3.h"
#include "SimulationContext.h"
#include "UnitConversions.h"

#include <math.h>

namespace sisprod::fluidtracking {

namespace {

/// The GOR tracking leaves the GOR of a fluid alone only while the fluid's
/// PVTSim RS-Pb table is in use; a fluid still waiting for its table is tracked.
bool usesSaturationTableGasOilRatio(const ProFlu &fluid) {
    return fluid.corrSat == 4 && !fluid.awaitingSaturationTable;
}

void transportBlackOilBalances(const FluidTrackingState &state, const BlackOilFace &left,
                               const BlackOilFace &right, const BlackOilCell &cell,
                               const BlackOilSource &source, BlackOilBalance &balance, double dx,
                               double flowArea, int i, Vcr<double> &rgo, Vcr<double> &dg, Vcr<double> &yco2,
                               Vcr<double> &API, Vcr<double> &BSW, Vcr<double> &denag, Vcr<double> &VISCL,
                               Vcr<double> &VISCH, double dt) {
    if (hasMultipleFluidsOrNetwork(state)) {
        balance.MultPe = 0.;
        if (state.celula[i].flui.dStockTankVaporMassFraction < 1. - 1e-15)
            balance.MultPe = state.celula[i].QL * (1 - left.betI) * (1 - left.bsw) / left.oilVolumeFactor;
        balance.MultPd = 0.;
        if (state.celula[i + 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
            balance.MultPd =
                state.celula[i + 1].QL * (1 - right.betI) * (1 - right.bsw) / right.oilVolumeFactor;
        balance.residuoP = (balance.volpesFim - state.celula[i].VolPesaST) * flowArea / dt +
                           (balance.MultPd - balance.MultPe) / dx - source.deadOil / dx;
        balance.MultAe = 0.;
        if (state.celula[i].flui.dStockTankVaporMassFraction < 1. - 1e-15)
            balance.MultAe = state.celula[i].QL * (1 - left.betI) * left.bsw / left.oilVolumeFactor;
        balance.MultAd = 0.;
        if (state.celula[i + 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
            balance.MultAd = state.celula[i + 1].QL * (1 - right.betI) * right.bsw / right.oilVolumeFactor;
        balance.residuoA = (balance.volaguaFim - state.celula[i].VolAguaST) * flowArea / dt +
                           (balance.MultAd - balance.MultAe) / dx - source.water / dx;
    }
    if (cell.liquidHoldup > (*state.vg1dSP).localtiny &&
        cell.complementaryFraction < (1. - (*state.vg1dSP).localtiny) &&
        cell.bsw < (1. - (*state.vg1dSP).localtiny)) {
        rgo[i] = (balance.volleveFim - balance.residuo * dt / flowArea) * cell.oilVolumeFactor /
                 (cell.liquidHoldup * (1 - cell.complementaryFraction) * (1 - cell.bsw));
        if (rgo[i] > (*state.vg1dSP).RGOMax)
            rgo[i] = (*state.vg1dSP).RGOMax;
    } else if (cell.complementaryFraction >= (1. - (*state.vg1dSP).localtiny) ||
               cell.bsw >= (1. - (*state.vg1dSP).localtiny))
        rgo[i] = 0.;
    else
        rgo[i] = (*state.vg1dSP).RGOMax;

    if (balance.volleveFim > 1e-5 && state.arq.flashCompleto == 0 &&
        ((source.freeGas >= 0 || source.dissolvedGas > 0) ||
         ((balance.MultGd < 0 || balance.MultGe > 0) || (balance.MultOd < 0 || balance.MultOe > 0)))) {
        dg[i] = (dt * (source.dgO * source.dissolvedGas / dx + source.dgG * source.freeGas / dx +
                       1. * cell.dgini * balance.residuo -
                       (right.dgO * balance.MultOd - left.dgO * balance.MultOe) / dx -
                       (right.dgG * balance.MultGd - left.dgG * balance.MultGe) / dx) +
                 cell.dgini * state.celula[i].VolLeveST * flowArea) /
                (balance.volleveFim * flowArea - 0. * balance.residuo * dt);
        yco2[i] = (dt * (source.yco2O * source.dissolvedGas / dx + source.yco2G * source.freeGas / dx +
                         1. * cell.yco2ini * balance.residuo -
                         (right.yco2O * balance.MultOd - left.yco2O * balance.MultOe) / dx -
                         (right.yco2G * balance.MultGd - left.yco2G * balance.MultGe) / dx) +
                   cell.yco2ini * state.celula[i].VolLeveST * flowArea) /
                  (balance.volleveFim * flowArea - 0. * balance.residuo * dt);
        if (yco2[i] < 0.)
            yco2[i] = 0.;
        else if (yco2[i] > 1.)
            yco2[i] = 1.;
    } else {
        dg[i] = cell.dgini;
        yco2[i] = cell.yco2ini;
    }
    if (tracksBlackOilOilProperties(state)) {
        if (balance.volpesFim > 1e-3 && (source.deadOil > 0 || (balance.MultPd < 0 || balance.MultPe > 0))) {
            double denmixSTDF = 141.5 / (131.5 + source.API);
            double denmixSTDini = 141.5 / (131.5 + cell.APIini);
            double denmixSTD1 = 141.5 / (131.5 + right.API);
            double denmixSTD0 = 141.5 / (131.5 + left.API);
            API[i] = (dt * (denmixSTDF * source.deadOil / dx + 1. * denmixSTDini * balance.residuoP -
                            (denmixSTD1 * balance.MultPd - denmixSTD0 * balance.MultPe) / dx) +
                      denmixSTDini * state.celula[i].VolPesaST * flowArea) /
                     (balance.volpesFim * flowArea - 0. * balance.residuoP * dt);
            API[i] = 141.5 / API[i] - 131.5;
            VISCL[i] = (dt * (source.viscL * source.deadOil / dx + 1. * cell.viscLini * balance.residuoP -
                              (right.viscL * balance.MultPd - left.viscL * balance.MultPe) / dx) +
                        cell.viscLini * state.celula[i].VolPesaST * flowArea) /
                       (balance.volpesFim * flowArea - 0. * balance.residuoP * dt);
            VISCH[i] = (dt * (source.viscH * source.deadOil / dx + 1. * cell.viscHini * balance.residuoP -
                              (right.viscH * balance.MultPd - left.viscH * balance.MultPe) / dx) +
                        cell.viscHini * state.celula[i].VolPesaST * flowArea) /
                       (balance.volpesFim * flowArea - 0. * balance.residuoP * dt);
        } else {
            API[i] = cell.APIini;
            VISCL[i] = cell.viscLini;
            VISCH[i] = cell.viscHini;
        }
    }
    if (hasMultipleFluidsOrNetwork(state)) {
        if ((balance.volaguaFim + balance.volpesFim) > 1e-3 &&
            ((source.deadOil > 0 || source.water > 0) ||
             ((balance.MultPd < 0 || balance.MultPe > 0) || (balance.MultAd < 0 || balance.MultAe > 0)))) {
            BSW[i] = (dt * (source.BSW * (source.water + source.deadOil) / dx +
                            1. * cell.BSWini * (balance.residuoA + balance.residuoP) -
                            (right.BSW * (balance.MultAd + balance.MultPd) -
                             left.BSW * (balance.MultAe + balance.MultPe)) /
                                dx) +
                      cell.BSWini * (state.celula[i].VolAguaST + state.celula[i].VolPesaST) * flowArea) /
                     ((balance.volaguaFim + balance.volpesFim) * flowArea -
                      0. * (balance.residuoA + balance.residuoP) * dt);
            denag[i] = (dt * (source.denag * (source.water) / dx + 1. * cell.denagini * (balance.residuoA) -
                              (right.denag * (balance.MultAd) - left.denag * (balance.MultAe)) / dx) +
                        cell.denagini * (state.celula[i].VolAguaST) * flowArea) /
                       ((balance.volaguaFim) * flowArea - 0. * (balance.residuoA) * dt);
            if (BSW[i] < 0.)
                BSW[i] = 0.;
            else if (BSW[i] > 1.)
                BSW[i] = 1.;
            if (denag[i] < 1.)
                denag[i] = 1.;
        } else
            BSW[i] = cell.BSWini;
        denag[i] = cell.denagini;
    }
}

void blackOilSourceCellFluid(const FluidTrackingState &state, BlackOilSource &source, int i,
                             double temperatureHigh, double tL) {
    if (state.celula[i].acsr.tipo == kAccessoryChoke || state.celula[i].acsr.tipo == kAccessoryVolumetricPump) {
        source.dgO = state.celula[i].flui.Deng;
        source.yco2O = state.celula[i].flui.yco2;
        double sourceGasOilRatio = state.celula[i].flui.RGO;
        source.stockTankQuality = state.celula[i].flui.dStockTankVaporMassFraction;
        double rholiq = (1 - state.celula[i].flui.BSW) * (1000 * 141.5 / (131.5 + state.celula[i].flui.API)) +
                        state.celula[i].flui.BSW * 1000 * state.celula[i].flui.Denag;
        double rhogas = state.celula[i].flui.Deng * kAirDensityAtStandardConditions;
        source.rholST = rholiq + rhogas * sourceGasOilRatio * (1. - state.celula[i].flui.BSW);
        source.rhogST = rhogas;
        double rsF = state.celula[i].flui.RS(state.celula[i].pres, state.celula[i].temp) *
                                        (6.29 / 35.31467);
        double dissolvedGasDensityRatio = 1 / state.celula[i].flui.rDgD;
        source.razdgl = 1 / state.celula[i].flui.rDgL;
        source.dissolvedGas =
            (source.dissolvedGas + source.freeGas) * (dissolvedGasDensityRatio * rsF *
                                                      (1. - state.celula[i].flui.BSW) / source.rholST);
        if (hasMultipleFluidsOrNetwork(state)) {
            double rhoPSTF =
                (1 - state.celula[i].flui.BSW) * (1000 * 141.5 / (131.5 + state.celula[i].flui.API)) +
                state.celula[i].flui.BSW * 1000 * state.celula[i].flui.Denag;
            source.deadOil *= ((1 - state.celula[i].flui.BSW) / rhoPSTF);
            source.water *= (state.celula[i].flui.BSW / rhoPSTF);
            source.API = state.celula[i].flui.API;
            source.BSW = state.celula[i].flui.BSW;
            source.viscL = state.celula[i].flui.VisOM(tL);
            source.viscH = state.celula[i].flui.VisOM(temperatureHigh);
        }
    } else if ((*state.celula[i].acsrL).tipo == kAccessoryChoke ||
               (*state.celula[i].acsrL).tipo == kAccessoryVolumetricPump) {
        double rholiq;
        double rhogas;

        if (i > 0) {
            source.dgO = state.celula[i - 1].flui.Deng;
            source.yco2O = state.celula[i - 1].flui.yco2;
            double sourceGasOilRatio = state.celula[i - 1].flui.RGO;
            rholiq =
                (1 - state.celula[i - 1].flui.BSW) * (1000 * 141.5 / (131.5 + state.celula[i - 1].flui.API)) +
                state.celula[i - 1].flui.BSW * 1000 * state.celula[i - 1].flui.Denag;
            rhogas = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
            source.stockTankQuality = state.celula[i - 1].flui.dStockTankVaporMassFraction;
            source.rholST = rholiq + rhogas * sourceGasOilRatio * (1. - state.celula[i - 1].flui.BSW);
            source.rhogST = rhogas;
            double rsF =
                state.celula[i - 1].flui.RS(state.celula[i].pres, state.celula[i].temp) *
                (6.29 / 35.31467);
            double dissolvedGasDensityRatio = 1 / state.celula[i - 1].flui.rDgD;
            source.razdgl = 1 / state.celula[i - 1].flui.rDgL;
            source.dissolvedGas =
                (source.dissolvedGas + source.freeGas) * (dissolvedGasDensityRatio * rsF *
                                                          (1. - state.celula[i - 1].flui.BSW) / source.rholST);
            if (hasMultipleFluidsOrNetwork(state)) {
                double rhoPSTF = (1 - state.celula[i - 1].flui.BSW) *
                                     (1000 * 141.5 / (131.5 + state.celula[i - 1].flui.API)) +
                                 state.celula[i - 1].flui.BSW * 1000 * state.celula[i - 1].flui.Denag;
                source.deadOil *= ((1 - state.celula[i - 1].flui.BSW) / rhoPSTF);
                source.water *= (state.celula[i - 1].flui.BSW / rhoPSTF);
                source.API = state.celula[i - 1].flui.API;
                source.BSW = state.celula[i - 1].flui.BSW;
                source.denag = state.celula[i - 1].flui.Denag;
                source.viscL = state.celula[i - 1].flui.VisOM(tL);
                source.viscH = state.celula[i - 1].flui.VisOM(temperatureHigh);
            }
        } else {
            source.dgO = state.celula[i].flui.Deng;
            source.yco2O = state.celula[i].flui.yco2;
            double sourceGasOilRatio = state.celula[i].flui.RGO;
            rholiq = (1 - state.celula[i].flui.BSW) * (1000 * 141.5 / (131.5 + state.celula[i].flui.API)) +
                     state.celula[i].flui.BSW * 1000 * state.celula[i].flui.Denag;
            rhogas = state.celula[i].flui.Deng * kAirDensityAtStandardConditions;
            source.stockTankQuality = state.celula[i].flui.dStockTankVaporMassFraction;
            source.rholST = rholiq + rhogas * sourceGasOilRatio * (1. - state.celula[i].flui.BSW);
            source.rhogST = rhogas;
            (void)(state.celula[i].flui.RS(state.celula[i].pres, state.celula[i].temp) *
                   (6.29 / 35.31467));
            double dissolvedGasDensityRatio = 1 / state.celula[i].flui.rDgD;
            source.razdgl = 1 / state.celula[i].flui.rDgL;
            source.dissolvedGas =
                (source.dissolvedGas + source.freeGas) *
                (dissolvedGasDensityRatio * state.celula[i].flui.RS(state.celula[i].pres, state.celula[i].temp) *
                 (6.29 / 35.31467) *
                 (1. - state.celula[i].flui.BSW) / source.rholST);
            if (hasMultipleFluidsOrNetwork(state)) {
                double rhoPSTF =
                    (1 - state.celula[i].flui.BSW) * (1000 * 141.5 / (131.5 + state.celula[i].flui.API)) +
                    state.celula[i].flui.BSW * 1000 * state.celula[i].flui.Denag;
                source.deadOil *= ((1 - state.celula[i].flui.BSW) / rhoPSTF);
                source.water *= (state.celula[i].flui.BSW / rhoPSTF);
                source.API = state.celula[i].flui.API;
                source.BSW = state.celula[i].flui.BSW;
                source.denag = state.celula[i].flui.Denag;
                source.viscL = state.celula[i].flui.VisOM(tL);
                source.viscH = state.celula[i].flui.VisOM(temperatureHigh);
            }
        }
    }
}

void blackOilSourcePorous2D(const FluidTrackingState &state, BlackOilSource &source, ProFlu &fluF, int i,
                            double temperatureHigh, double tL) {
    if ((state.celula[i].fontemassLR + state.celula[i].fontemassGR) > 1e-15)
        fluF = state.celula[i].acsr.radialPoro.flup;
    else
        fluF = state.celula[i].flui;

    source.stockTankQuality = fluF.dStockTankVaporMassFraction;
    source.dgO = fluF.Deng;
    source.yco2O = fluF.yco2;
    double sourceGasOilRatio = fluF.RGO;

    source.rholST =
        (1 - state.celula[i].acsr.poroso2D.dados.transfer.BSW) * (1000 * 141.5 / (131.5 + fluF.API)) +
        state.celula[i].acsr.poroso2D.dados.transfer.BSW * 1000 * fluF.Denag +
        fluF.Deng * kAirDensityAtStandardConditions * sourceGasOilRatio *
            (1. - state.celula[i].acsr.poroso2D.dados.transfer.BSW);
    double rsF = fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                                    (6.29 / 35.31467);
    double dissolvedGasDensityRatio = 1 / fluF.rDgD;
    source.razdgl = 1 / fluF.rDgL;
    source.dissolvedGas = (source.dissolvedGas + source.freeGas) * dissolvedGasDensityRatio *
                          (fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                           (6.29 / 35.31467) *
                           (1. - state.celula[i].acsr.poroso2D.dados.transfer.BSW) / source.rholST);
    if (hasMultipleFluidsOrNetwork(state)) {
        convertBlackOilPorousRates(state, source, fluF, state.celula[i].acsr.poroso2D.dados.transfer.BSW,
                                   rsF, temperatureHigh, tL);
    }
}

void blackOilSourceRadialPorous(const FluidTrackingState &state, BlackOilSource &source, ProFlu &fluF, int i,
                                double temperatureHigh, double tL) {
    if ((state.celula[i].fontemassLR + state.celula[i].fontemassGR) > 1e-15)
        fluF = state.celula[i].acsr.radialPoro.flup;
    else
        fluF = state.celula[i].flui;

    source.stockTankQuality = fluF.dStockTankVaporMassFraction;
    source.dgO = fluF.Deng;
    source.yco2O = fluF.yco2;
    double sourceGasOilRatio = fluF.RGO;

    source.rholST = (1 - state.celula[i].acsr.radialPoro.BSW) * (1000 * 141.5 / (131.5 + fluF.API)) +
                    state.celula[i].acsr.radialPoro.BSW * 1000 * fluF.Denag +
                    fluF.Deng * kAirDensityAtStandardConditions * sourceGasOilRatio *
                        (1. - state.celula[i].acsr.radialPoro.BSW);
    double rsF = fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                                    (6.29 / 35.31467);
    double dissolvedGasDensityRatio = 1 / fluF.rDgD;
    source.razdgl = 1 / fluF.rDgL;
    source.dissolvedGas = (source.dissolvedGas + source.freeGas) * dissolvedGasDensityRatio *
                          (fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                           (6.29 / 35.31467) *
                           (1. - state.celula[i].acsr.radialPoro.BSW) / source.rholST);
    if (hasMultipleFluidsOrNetwork(state)) {
        convertBlackOilPorousRates(state, source, fluF, state.celula[i].acsr.radialPoro.BSW,
                                   rsF, temperatureHigh, tL);
    }
}

void blackOilSourceLeak(const FluidTrackingState &state, BlackOilSource &source, int i,
                        double temperatureHigh, double tL) {
    ProFlu fluF;
    if (state.celula[i].acsr.fontechk.presT > state.celula[i].acsr.fontechk.pamb) {
        fluF = state.celula[i].acsr.fontechk.fluidoP;
    } else {
        fluF = state.celula[i].acsr.fontechk.fluidoPamb;
    }
    source.dgO = fluF.Deng;
    source.yco2O = fluF.yco2;
    double sourceGasOilRatio = fluF.RGO;
    source.stockTankQuality = fluF.dStockTankVaporMassFraction;

    if (fluF.BSW < 1 - (*state.vg1dSP).localtiny)
        source.rholST = (1 - fluF.BSW) * (1000 * 141.5 / (131.5 + fluF.API)) + fluF.BSW * 1000 * fluF.Denag +
                        fluF.Deng * kAirDensityAtStandardConditions * sourceGasOilRatio * (1. - fluF.BSW);
    else
        source.rholST = fluF.BSW * 1000 * fluF.Denag;

    double rsF = fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                                    (6.29 / 35.31467);
    double dissolvedGasDensityRatio = 1 / fluF.rDgD;
    source.razdgl = 1 / fluF.rDgL;
    if (state.celula[i].acsr.fontechk.ambGas != 1 || (source.dissolvedGas + source.freeGas) < 0.)
        source.dissolvedGas = (source.dissolvedGas + source.freeGas) * dissolvedGasDensityRatio *
                              (fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                               (6.29 / 35.31467) *
                               (1. - fluF.BSW) / source.rholST);
    else
        source.dissolvedGas = 0.;
    if (hasMultipleFluidsOrNetwork(state)) {
        double bswaux = fluF.BSW;
        double contrabsw = 1. - bswaux;
        if (contrabsw <= (*state.vg1dSP).localtiny)
            contrabsw = 0.9 * (*state.vg1dSP).localtiny;
        double rhoPSTF;
        if (contrabsw > (*state.vg1dSP).localtiny)
            rhoPSTF = (1000 * 141.5 / (131.5 + fluF.API)) + (bswaux / contrabsw) * 1000 * fluF.Denag +
                      fluF.Deng * kAirDensityAtStandardConditions * rsF;
        else
            rhoPSTF = 1000 * fluF.Denag;
        if (contrabsw > (*state.vg1dSP).localtiny) {
            source.deadOil *= (1. / rhoPSTF);
            source.water *= ((bswaux / contrabsw) / rhoPSTF);
        } else {
            source.deadOil = 0.;
            source.water *= (1 / (fluF.BSW * 1000 * fluF.Denag));
        }
        source.API = fluF.API;
        source.BSW = fluF.BSW;
        source.denag = fluF.Denag;
        source.viscL = fluF.VisOM(tL);
        source.viscH = fluF.VisOM(temperatureHigh);
    }
}

void blackOilSourceInflowPerformance(const FluidTrackingState &state, BlackOilSource &source, ProFlu &fluF,
                                     int i, double temperatureHigh, double tL) {
    if ((state.celula[i].acsr.ipr.Pres) > state.celula[i].pres)
        fluF = state.celula[i].acsr.ipr.FluidoPro;
    else
        fluF = state.celula[i].flui;

    source.stockTankQuality = fluF.dStockTankVaporMassFraction;
    source.dgO = fluF.Deng;
    source.yco2O = fluF.yco2;
    double sourceGasOilRatio = fluF.RGO;

    source.rholST = (1 - fluF.BSW) * (1000 * 141.5 / (131.5 + fluF.API)) + fluF.BSW * 1000 * fluF.Denag +
                    fluF.Deng * kAirDensityAtStandardConditions * sourceGasOilRatio * (1. - fluF.BSW);
    double solutionGasRatioSource = fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                                    (6.29 / 35.31467);
    double dissolvedGasDensityRatio = 1 / fluF.rDgD;
    source.razdgl = 1 / fluF.rDgL;
    source.dissolvedGas =
        (source.dissolvedGas + source.freeGas) * dissolvedGasDensityRatio *
        (fluF.RS(state.celula[i].pres, state.celula[i].temp) *
         (6.29 / 35.31467) * (1. - fluF.BSW) / source.rholST);
    if (hasMultipleFluidsOrNetwork(state)) {
        convertBlackOilPorousRates(state, source, fluF, fluF.BSW, solutionGasRatioSource, temperatureHigh,
                                   tL);
    }
}

void blackOilSourceMultipleSource(const FluidTrackingState &state, BlackOilSource &source, ProFlu &fluF,
                                  int i, double temperatureHigh, double tL) {
    if ((state.celula[i].acsr.injm.MassC + state.celula[i].acsr.injm.MassG + state.celula[i].acsr.injm.MassP) >
        0.)
        fluF = state.celula[i].acsr.injm.FluidoPro;
    else
        fluF = state.celula[i].flui;

    source.stockTankQuality = fluF.dStockTankVaporMassFraction;
    source.dgO = fluF.Deng;
    source.yco2O = fluF.yco2;
    double sourceGasOilRatio = fluF.RGO;

    double rsF = fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                                    (6.29 / 35.31467);
    double dissolvedGasDensityRatio = 1 / fluF.rDgD;
    source.razdgl = 1 / fluF.rDgL;
    source.rholST = (1 - fluF.BSW) * (1000 * 141.5 / (131.5 + fluF.API)) + fluF.BSW * 1000 * fluF.Denag +
                    fluF.Deng * kAirDensityAtStandardConditions * sourceGasOilRatio * (1. - fluF.BSW);
    source.dissolvedGas =
        (source.dissolvedGas + source.freeGas) * dissolvedGasDensityRatio *
        (fluF.RS(state.celula[i].pres, state.celula[i].temp) *
         (6.29 / 35.31467) * (1. - fluF.BSW) / source.rholST);

    if (hasMultipleFluidsOrNetwork(state)) {
        convertBlackOilInjectionRates(state, source, fluF, rsF, temperatureHigh,
                                      tL);
    }
}

void blackOilSourceLiquidInjection(const FluidTrackingState &state, BlackOilSource &source, ProFlu &fluF,
                                   int i, double temperatureHigh, double tL) {
    if (state.celula[i].acsr.injl.QLiq > 0.)
        fluF = state.celula[i].acsr.injl.FluidoPro;
    else
        fluF = state.celula[i].flui;

    source.stockTankQuality = fluF.dStockTankVaporMassFraction;
    source.dgO = fluF.Deng;
    source.yco2O = fluF.yco2;
    double sourceGasOilRatio = fluF.RGO;

    double rsF = fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                                    (6.29 / 35.31467);
    double dissolvedGasDensityRatio = 1 / fluF.rDgD;
    source.razdgl = 1 / fluF.rDgL;
    if (fluF.BSW < 1 - (*state.vg1dSP).localtiny)
        source.rholST = (1 - fluF.BSW) * (1000 * 141.5 / (131.5 + fluF.API)) + fluF.BSW * 1000 * fluF.Denag +
                        fluF.Deng * kAirDensityAtStandardConditions * sourceGasOilRatio * (1. - fluF.BSW);
    else
        source.rholST = fluF.BSW * 1000 * fluF.Denag;
    source.dissolvedGas =
        (source.dissolvedGas + source.freeGas) * dissolvedGasDensityRatio *
        (fluF.RS(state.celula[i].pres, state.celula[i].temp) *
         (6.29 / 35.31467) * (1. - fluF.BSW) / source.rholST);

    if (hasMultipleFluidsOrNetwork(state)) {
        convertBlackOilInjectionRates(state, source, fluF, rsF, temperatureHigh,
                                      tL);
    }
}

void blackOilSourceWetGasInjection(const FluidTrackingState &state, BlackOilSource &source, ProFlu &fluF,
                                   int i, double temperatureHigh, double temperatureLow) {
    if (state.celula[i].acsr.injg.QGas > 0.)
        fluF = state.celula[i].acsr.injg.FluidoPro;
    else
        fluF = state.celula[i].flui;

    source.stockTankQuality = fluF.dStockTankVaporMassFraction;
    source.dgO = fluF.Deng;
    source.yco2O = fluF.yco2;
    double sourceGasOilRatio = fluF.RGO;

    double rsF = fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                                    (6.29 / 35.31467);
    double dissolvedGasDensityRatio = 1 / fluF.rDgD;
    source.razdgl = 1 / fluF.rDgL;
    if (state.celula[i].acsr.injg.FluidoPro.BSW < 1 - (*state.vg1dSP).localtiny)
        source.rholST = (1 - fluF.BSW) * (1000 * 141.5 / (131.5 + fluF.API)) + fluF.BSW * 1000 * fluF.Denag +
                        fluF.Deng * kAirDensityAtStandardConditions * sourceGasOilRatio * (1. - fluF.BSW);
    else
        source.rholST = fluF.BSW * 1000 * fluF.Denag;
    source.dissolvedGas =
        (source.dissolvedGas + source.freeGas) * dissolvedGasDensityRatio *
        (fluF.RS(state.celula[i].pres, state.celula[i].temp) *
         (6.29 / 35.31467) * (1. - fluF.BSW) / source.rholST);

    if (hasMultipleFluidsOrNetwork(state)) {
        double bswaux = fluF.BSW;
        double contrabsw = 1. - bswaux;
        if (contrabsw < (*state.vg1dSP).localtiny)
            contrabsw = 0.9 * (*state.vg1dSP).localtiny;
        double rhoPSTF;
        if (contrabsw > (*state.vg1dSP).localtiny)
            rhoPSTF = (1000 * 141.5 / (131.5 + fluF.API)) + (bswaux / contrabsw) * 1000 * fluF.Denag +
                      fluF.Deng * kAirDensityAtStandardConditions * rsF;
        else
            rhoPSTF = 1000 * fluF.Denag;
        if (contrabsw > (*state.vg1dSP).localtiny) {
            source.deadOil *= (1. / rhoPSTF);
            source.water *= ((bswaux / contrabsw) / rhoPSTF);
        } else {
            source.deadOil = 0.;
            source.water *= (1 / (fluF.BSW * 1000 * fluF.Denag));
        }
        source.API = fluF.API;
        source.BSW = fluF.BSW;
        source.denag = state.celula[i].acsr.injg.FluidoPro.Denag;
        source.viscL = fluF.VisOM(temperatureLow);
        source.viscH = fluF.VisOM(temperatureHigh);
    }
}

void upwindLeftFaceGasProperties(const FluidTrackingState &state, BlackOilFace &left, int i) {
    if ((i > 0 || state.arq.ConContEntrada == 1) && state.celula[i].QG > 0) {
        left.rhogST = (*state.celula[i].fluiL).Deng * kAirDensityAtStandardConditions;
        left.dgG = (*state.celula[i].fluiL).Deng;
        left.yco2G = (*state.celula[i].fluiL).yco2;
    } else {
        left.rhogST = state.celula[i].flui.Deng * kAirDensityAtStandardConditions;
        left.dgG = state.celula[i].flui.Deng;
        left.yco2G = state.celula[i].flui.yco2;
    }
}

void upwindRightFaceLiquidProperties(const FluidTrackingState &state, BlackOilFace &right, int i,
                                     double tH, double temperatureLow) {
    if (state.celula[i + 1].QL < 0.) {
        right.betI = state.celula[i + 1].betPigE;
        prepareBlackOilLiquidFace(right, state.celula[i + 1].flui, state.celula[i + 1].pres,
                                  state.celula[i + 1].temp, tH, temperatureLow);
    }
}

void upwindLeftFaceBlackOilLiquid(const FluidTrackingState &state, BlackOilFace &left, int i,
                                  double tH, double temperatureLow) {
    if ((i > 0 || state.arq.ConContEntrada == 1) && state.celula[i].QL >= 0.) {
        double upstreamPressure;
        double upstreamTemperature;
        if (i > 0) {
            upstreamPressure = state.celula[i - 1].pres;
            upstreamTemperature = state.celula[i - 1].temp;
        } else {
            upstreamPressure = state.presE;
            upstreamTemperature = state.tempE;
        }
        if (state.arq.ConContEntrada == 0)
            left.betI = state.celula[i - 1].betPigD;
        else
            left.betI = state.betaE;
        prepareBlackOilLiquidFace(left, (*state.celula[i].fluiL), upstreamPressure, upstreamTemperature,
                                  tH, temperatureLow);
    } else {
        left.betI = state.celula[i].betPigE;
        prepareBlackOilLiquidFace(left, state.celula[i].flui, state.celula[i].pres, state.celula[i].temp,
                                  tH, temperatureLow);
    }
}

void transportCellBlackOilProperties(const FluidTrackingState &state, int i, Vcr<double> &rgo,
                                     Vcr<double> &dg, Vcr<double> &yco2, Vcr<double> &API, Vcr<double> &BSW,
                                     Vcr<double> &denag, Vcr<double> &VISCL, Vcr<double> &VISCH,
                                     double temperatureHigh, double temperatureLow, double dt) {
    BlackOilBalance balance;
    double flowArea = state.celula[i].duto.area;
    double dx = state.celula[i].dx;
    BlackOilFace left;
    BlackOilFace right;
    prepareBlackOilFaces(state, left, right, i, temperatureHigh, temperatureLow);

    BlackOilCell cell;
    BlackOilSource source;
    prepareBlackOilCellSourceBasis(state, cell, source, i, temperatureHigh, temperatureLow);
    ProFlu fluF;
    prepareBlackOilAccessorySource(state, source, fluF, i, temperatureHigh, temperatureLow);

    prepareBlackOilStockTankBalances(state, left, right, cell, source, balance, dx, flowArea, i, dt);
    transportBlackOilBalances(state, left, right, cell, source, balance, dx, flowArea, i, rgo, dg, yco2, API,
                              BSW, denag, VISCL, VISCH, dt);
    state.celula[i].VolLeveST = balance.volleveFim;
    state.celula[i].VolPesaST = balance.volpesFim;
    state.celula[i].VolAguaST = balance.volaguaFim;
}

void convertBlackOilPorousRates(const FluidTrackingState &state, BlackOilSource &source, const ProFlu &fluF,
                                const double &sourceWaterCut, double rsF,
                                double tH, double tL) {
    double bswaux = sourceWaterCut;
    double contrabsw = 1. - bswaux;
    if (contrabsw <= (*state.vg1dSP).localtiny)
        contrabsw = 0.9 * (*state.vg1dSP).localtiny;
    double rhoPSTF;
    if (contrabsw > 0)
        rhoPSTF = (1000 * 141.5 / (131.5 + fluF.API)) + (bswaux / contrabsw) * 1000 * fluF.Denag +
                  fluF.Deng * kAirDensityAtStandardConditions * rsF;
    else
        rhoPSTF = 1000 * fluF.Denag;
    if (contrabsw > (*state.vg1dSP).localtiny) {
        source.deadOil *= (1. / rhoPSTF);
        source.water *= ((bswaux / contrabsw) / rhoPSTF);
    } else {
        source.deadOil = 0.;
        source.water *= (1 / (sourceWaterCut * 1000 * fluF.Denag));
    }
    source.API = fluF.API;
    source.BSW = sourceWaterCut;
    source.denag = fluF.Denag;
    source.viscL = fluF.VisOM(tL);
    source.viscH = fluF.VisOM(tH);
}

void convertBlackOilInjectionRates(const FluidTrackingState &state, BlackOilSource &source,
                                   const ProFlu &fluF, double rsF, double tH,
                                   double temperatureLow) {
    double bswaux = fluF.BSW;
    double contrabsw = 1. - bswaux;
    if (contrabsw < (*state.vg1dSP).localtiny)
        contrabsw = 0.9 * (*state.vg1dSP).localtiny;
    double rhoPSTF;
    if (contrabsw > (*state.vg1dSP).localtiny)
        rhoPSTF = (1000 * 141.5 / (131.5 + fluF.API)) + (bswaux / contrabsw) * 1000 * fluF.Denag +
                  fluF.Deng * kAirDensityAtStandardConditions * rsF;
    else
        rhoPSTF = 1000 * fluF.Denag;
    if (contrabsw > (*state.vg1dSP).localtiny) {
        source.deadOil *= (1. / rhoPSTF);
        source.water *= ((bswaux / contrabsw) / rhoPSTF);
    } else {
        source.deadOil = 0.;
        source.water *= (1 / (fluF.BSW * 1000 * fluF.Denag));
    }
    source.API = fluF.API;
    source.BSW = fluF.BSW;
    source.denag = fluF.Denag;
    source.viscL = fluF.VisOM(temperatureLow);
    source.viscH = fluF.VisOM(tH);
}

void prepareBlackOilLiquidFace(BlackOilFace &face, const ProFlu &fluid, const double &pressure,
                               const double &temperature, double tH, double tL) {
    face.solutionGasRatio = fluid.RS(pressure, temperature);
    face.oilVolumeFactor = fluid.BOFunc(pressure, temperature, face.solutionGasRatio);
    face.waterVolumeFactor = fluid.BAFunc(pressure, temperature);
    face.bsw = fluid.BSW * face.waterVolumeFactor /
               (face.oilVolumeFactor + face.waterVolumeFactor * fluid.BSW - fluid.BSW * face.oilVolumeFactor);
    face.solutionGasRatio =
        face.solutionGasRatio * 6.29 / 35.31467;
    face.dgO = fluid.Deng;
    face.razdgd = 1 / fluid.rDgD;
    face.razdgl = 1 / fluid.rDgL;
    face.yco2O = fluid.yco2;
    face.API = fluid.API;
    face.BSW = fluid.BSW;
    face.denag = fluid.Denag;
    face.viscL = fluid.VisOM(tL);
    face.viscH = fluid.VisOM(tH);
}

void preparePhaseLiquidFace(PhaseFace &face, const ProFlu &fluid, const double &pressure,
                            const double &temperature, double tH, double tL) {
    double rs = fluid.RS(pressure, temperature);
    face.oilVolumeFactor = fluid.BOFunc(pressure, temperature, rs);
    face.waterVolumeFactor = fluid.BAFunc(pressure, temperature);
    face.bsw = fluid.BSW * face.waterVolumeFactor /
               (face.oilVolumeFactor + face.waterVolumeFactor * fluid.BSW - fluid.BSW * face.oilVolumeFactor);
    face.BSW = fluid.BSW;
    face.denag = fluid.Denag;
    face.viscL = fluid.VisOM(tL);
    face.viscH = fluid.VisOM(tH);
}

void convertPhaseInjectionRates(const FluidTrackingState &state, PhaseSource &source, const ProFlu &fluid,
                                double rsF, double tH,
                                double tL) {
    double bswaux = fluid.BSW;
    double contrabsw = 1. - bswaux;
    if (contrabsw < (*state.vg1dSP).localtiny)
        contrabsw = 0.9 * (*state.vg1dSP).localtiny;
    double rhoPSTF;
    if (contrabsw > (*state.vg1dSP).localtiny)
        rhoPSTF = (1000 * 141.5 / (131.5 + fluid.API)) + (bswaux / contrabsw) * 1000 * fluid.Denag +
                  fluid.Deng * kAirDensityAtStandardConditions * rsF;
    else
        rhoPSTF = 1000 * fluid.Denag;
    if (contrabsw > (*state.vg1dSP).localtiny) {
        source.deadOil *= (1. / rhoPSTF);
        source.water *= ((bswaux / contrabsw) / rhoPSTF);
    } else {
        source.deadOil = 0.;
        source.water *= (1 / (fluid.BSW * 1000 * fluid.Denag));
    }
    source.BSW = fluid.BSW;
    source.denag = fluid.Denag;
    source.viscL = fluid.VisOM(tL);
    source.viscH = fluid.VisOM(tH);
}

void convertPhasePorousRates(const FluidTrackingState &state, PhaseSource &source, const ProFlu &fluid,
                             const double &sourceWaterCut, double rsF,
                             double tH, double tL) {
    double bswaux = sourceWaterCut;
    double contrabsw = 1. - bswaux;
    if (contrabsw <= (*state.vg1dSP).localtiny)
        contrabsw = 0.9 * (*state.vg1dSP).localtiny;
    double rhoPSTF;
    if (contrabsw > 0)
        rhoPSTF = (1000 * 141.5 / (131.5 + fluid.API)) + (bswaux / contrabsw) * 1000 * fluid.Denag +
                  fluid.Deng * kAirDensityAtStandardConditions * rsF;
    else
        rhoPSTF = 1000 * fluid.Denag;
    if (contrabsw > (*state.vg1dSP).localtiny) {
        source.deadOil *= (1. / rhoPSTF);
        source.water *= ((bswaux / contrabsw) / rhoPSTF);
    } else {
        source.deadOil = 0.;
        source.water *= (1 / (sourceWaterCut * 1000 * fluid.Denag));
    }
    source.BSW = sourceWaterCut;
    source.denag = fluid.Denag;
    source.viscL = fluid.VisOM(tL);
    source.viscH = fluid.VisOM(tH);
}

bool hasMultipleFluidsOrNetwork(const FluidTrackingState &state) {
    return state.arq.nfluP > 1 || (*state.vg1dSP).chaverede != 0;
}

bool hasProductionFluidOrNetwork(const FluidTrackingState &state) {
    return state.arq.nfluP > 0 || (*state.vg1dSP).chaverede != 0;
}

bool tracksBlackOilOilProperties(const FluidTrackingState &state) {
    return (state.arq.nfluP > 1 && state.arq.flashCompleto == 0) || (*state.vg1dSP).chaverede != 0;
}

void computePhaseLiquidVolumeBalances(const FluidTrackingState &state, const PhaseFace &left,
                                      const PhaseFace &right, const PhaseSource &source,
                                      PhaseBalance &balance, double dx, double flowArea, int i, double dt) {
    if ((*state.vg1dSP).lixo5 < 1e-15 && state.arq.snaps != 1) {
        state.celula[i].VolPesaST = balance.volpesFim;
        state.celula[i].VolAguaST = balance.volaguaFim;
    }
    if (hasMultipleFluidsOrNetwork(state)) {
        balance.MultPe = 0.;
        if (state.celula[i].flui.dStockTankVaporMassFraction < 1. - 1e-15)
            balance.MultPe = state.celula[i].QL * (1 - left.betI) * (1 - left.bsw) / left.oilVolumeFactor;
        balance.MultPd = 0.;
        if (state.celula[i + 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
            balance.MultPd =
                state.celula[i + 1].QL * (1 - right.betI) * (1 - right.bsw) / right.oilVolumeFactor;
        balance.residuoP = (balance.volpesFim - state.celula[i].VolPesaST) * flowArea / dt +
                           (balance.MultPd - balance.MultPe) / dx - source.deadOil / dx;
        balance.MultAe = 0.;
        if (state.celula[i].flui.dStockTankVaporMassFraction < 1. - 1e-15)
            balance.MultAe = state.celula[i].QL * (1 - left.betI) * left.bsw / left.oilVolumeFactor;
        balance.MultAd = 0.;
        if (state.celula[i + 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
            balance.MultAd = state.celula[i + 1].QL * (1 - right.betI) * right.bsw / right.oilVolumeFactor;
        balance.residuoA = (balance.volaguaFim - state.celula[i].VolAguaST) * flowArea / dt +
                           (balance.MultAd - balance.MultAe) / dx - source.water / dx;
    }
}

void prepareBlackOilFaces(const FluidTrackingState &state, BlackOilFace &left, BlackOilFace &right, int i,
                          double temperatureHigh, double temperatureLow) {
    upwindLeftFaceBlackOilLiquid(state, left, i, temperatureHigh, temperatureLow);
    if (left.oilVolumeFactor < 1e-15)
        left.oilVolumeFactor = 1e-15;

    right.betI = state.celula[i].betPigD;
    right.solutionGasRatio = state.celula[i].flui.RS(state.celula[i].pres, state.celula[i].temp);
    right.oilVolumeFactor =
        state.celula[i].flui.BOFunc(state.celula[i].pres, state.celula[i].temp, right.solutionGasRatio);
    right.waterVolumeFactor = state.celula[i].flui.BAFunc(state.celula[i].pres, state.celula[i].temp);
    right.bsw = state.celula[i].flui.BSW * right.waterVolumeFactor /
                (right.oilVolumeFactor + right.waterVolumeFactor * state.celula[i].flui.BSW -
                 state.celula[i].flui.BSW * right.oilVolumeFactor);
    right.solutionGasRatio =
        right.solutionGasRatio * 6.29 / 35.31467;
    right.dgO = state.celula[i].flui.Deng;
    right.yco2O = state.celula[i].flui.yco2;
    right.API = state.celula[i].flui.API;
    right.BSW = state.celula[i].flui.BSW;
    right.denag = state.celula[i].flui.Denag;
    right.viscL = state.celula[i].flui.VisOM(temperatureLow);
    right.viscH = state.celula[i].flui.VisOM(temperatureHigh);
    right.razdgd = 1 / state.celula[i].flui.rDgD;
    right.razdgl = 1 / state.celula[i].flui.rDgL;

    upwindRightFaceLiquidProperties(state, right, i, temperatureHigh, temperatureLow);
    if (right.oilVolumeFactor < 1e-15)
        right.oilVolumeFactor = 1e-15;

    upwindLeftFaceGasProperties(state, left, i);

    right.rhogST = state.celula[i].flui.Deng * kAirDensityAtStandardConditions;
    right.dgG = state.celula[i].flui.Deng;
    right.yco2G = state.celula[i].flui.yco2;
    if (state.celula[i + 1].QG <= 0.) {
        right.rhogST = state.celula[i + 1].flui.Deng * kAirDensityAtStandardConditions;
        right.dgG = state.celula[i + 1].flui.Deng;
        right.yco2G = state.celula[i + 1].flui.yco2;
    }
}

void prepareBlackOilCellSourceBasis(const FluidTrackingState &state, BlackOilCell &cell,
                                    BlackOilSource &source, int i, double temperatureHigh,
                                    double temperatureLow) {
    cell.liquidHoldup = 1. - state.celula[i].alf;
    cell.complementaryFraction = state.celula[i].bet;
    cell.rholST = (1 - state.celula[i].flui.BSW) * (1000 * 141.5 / (131.5 + state.celula[i].flui.API)) +
                  state.celula[i].flui.BSW * 1000 * state.celula[i].flui.Denag;
    cell.rhog = state.celula[i].rgC;
    cell.rhogST = state.celula[i].flui.Deng * kAirDensityAtStandardConditions;
    cell.solutionGasRatio = state.celula[i].flui.RS(state.celula[i].pres, state.celula[i].temp);
    cell.razdgd = 1 / state.celula[i].flui.rDgD;
    cell.razdgl = 1 / state.celula[i].flui.rDgL;
    cell.oilVolumeFactor =
        state.celula[i].flui.BOFunc(state.celula[i].pres, state.celula[i].temp, cell.solutionGasRatio);
    cell.waterVolumeFactor = state.celula[i].flui.BAFunc(state.celula[i].pres, state.celula[i].temp);
    cell.bsw = state.celula[i].flui.BSW * cell.waterVolumeFactor /
               (cell.oilVolumeFactor + cell.waterVolumeFactor * state.celula[i].flui.BSW -
                state.celula[i].flui.BSW * cell.oilVolumeFactor);
    cell.solutionGasRatio =
        cell.solutionGasRatio * 6.29 / 35.31467;

    cell.dgini = state.celula[i].flui.Deng;
    cell.yco2ini = state.celula[i].flui.yco2;
    source.dissolvedGas = state.celula[i].fontemassLR;
    source.freeGas = state.celula[i].fontemassGR;
    source.deadOil = state.celula[i].fontemassLR;
    source.water = state.celula[i].fontemassLR;
    cell.APIini = state.celula[i].flui.API;
    cell.BSWini = state.celula[i].flui.BSW;
    cell.denagini = state.celula[i].flui.Denag;
    source.API = cell.APIini;
    source.BSW = cell.BSWini;
    source.denag = cell.denagini;
    source.dgO = cell.dgini;
    source.dgG = cell.dgini;
    source.yco2O = cell.yco2ini;
    source.yco2G = cell.yco2ini;
    cell.viscLini = state.celula[i].flui.VisOM(temperatureLow);
    cell.viscHini = state.celula[i].flui.VisOM(temperatureHigh);
    source.viscL = cell.viscLini;
    source.viscH = cell.viscHini;
    source.rholST = cell.rholST;
    source.rhogST = cell.rhogST;
    source.razdgl = 1.;
    source.stockTankQuality = 0.;
}

void blackOilSourceRecirculation(const FluidTrackingState &state, BlackOilSource &source, ProFlu &fluF,
                                 int i, double temperatureHigh, double tL) {
    const Cel &upstreamLeg = state.celula[state.celula[i].acsr.indMonRecic];
    const Cel &downstreamLeg = state.celula[state.celula[i].acsr.indJusRecic];
    if (downstreamLeg.pres > upstreamLeg.pres)
        fluF = downstreamLeg.flui;
    else
        fluF = upstreamLeg.flui;

            source.stockTankQuality = fluF.dStockTankVaporMassFraction;
            source.dgO = fluF.Deng;
            source.yco2O = fluF.yco2;
            double sourceGasOilRatio = fluF.RGO;

            double rsF = fluF.RS(state.celula[i].pres, state.celula[i].temp) * (6.29 / 35.31467);
            double dissolvedGasDensityRatio = 1 / fluF.rDgD;
            source.razdgl = 1 / fluF.rDgL;
            if (fluF.BSW < 1 - (*state.vg1dSP).localtiny)
                source.rholST = (1 - fluF.BSW) * (1000 * 141.5 / (131.5 + fluF.API)) + fluF.BSW * 1000 * fluF.Denag + fluF.Deng * 1.225 * sourceGasOilRatio * (1. - fluF.BSW);
            else
                source.rholST = fluF.BSW * 1000 * fluF.Denag;
            source.dissolvedGas = (source.dissolvedGas + source.freeGas) * dissolvedGasDensityRatio * (fluF.RS(state.celula[i].pres, state.celula[i].temp) * (6.29 / 35.31467) * (1. - fluF.BSW) / source.rholST);

            if (state.arq.nfluP > 1 || (*state.vg1dSP).chaverede != 0) {
                double bswaux = fluF.BSW;
                double contrabsw = 1. - bswaux;
                if (contrabsw < (*state.vg1dSP).localtiny)
                    contrabsw = 0.9 * (*state.vg1dSP).localtiny;
                double rhoPSTF;
                if (contrabsw > (*state.vg1dSP).localtiny)
                    rhoPSTF = (1000 * 141.5 / (131.5 + fluF.API)) + (bswaux / contrabsw) * 1000 * fluF.Denag + fluF.Deng * 1.225 * rsF;
                else
                    rhoPSTF = 1000 * fluF.Denag;
                if (contrabsw > (*state.vg1dSP).localtiny) {
                    source.deadOil *= (1. / rhoPSTF);
                    source.water *= ((bswaux / contrabsw) / rhoPSTF);
                } else {
                    source.deadOil = 0.;
                    source.water *= (1 / (fluF.BSW * 1000 * fluF.Denag));
                }
                source.API = fluF.API;
                source.BSW = fluF.BSW;
                source.denag = fluF.Denag;
                source.viscL = 0 * 30 + 1 * fluF.VisOM(tL);
                source.viscH = 0 * 20 + 1 * fluF.VisOM(temperatureHigh);
            }
        
}

void prepareBlackOilAccessorySource(const FluidTrackingState &state, BlackOilSource &source, ProFlu &fluF,
                                    int i, double temperatureHigh, double temperatureLow) {
    if (state.celula[i].acsr.tipo == kAccessoryGasInjection && state.celula[i].acsr.injg.seco == 1) {
        if (state.celula[i].acsr.injg.QGas > 0.)
            fluF = state.celula[i].acsr.injg.FluidoPro;
        else
            fluF = state.celula[i].flui;
        source.dgG = fluF.Deng;
        source.yco2G = fluF.yco2;
        source.rhogST = fluF.Deng * kAirDensityAtStandardConditions;
    } else if (state.celula[i].acsr.tipo == kAccessoryGasInjection && state.celula[i].acsr.injg.seco == 0) {
        blackOilSourceWetGasInjection(state, source, fluF, i, temperatureHigh, temperatureLow);
    } else if (state.celula[i].acsr.tipo == kAccessoryLiquidInjection) {
        blackOilSourceLiquidInjection(state, source, fluF, i, temperatureHigh, temperatureLow);
    } else if (state.celula[i].acsr.tipo == kAccessoryMultipleSource) {
        blackOilSourceMultipleSource(state, source, fluF, i, temperatureHigh, temperatureLow);
    } else if (state.celula[i].acsr.tipo == kAccessoryInflowPerformance) {
        blackOilSourceInflowPerformance(state, source, fluF, i, temperatureHigh, temperatureLow);
    } else if (state.celula[i].acsr.tipo == kAccessoryLeak) {
        blackOilSourceLeak(state, source, i, temperatureHigh, temperatureLow);
    } else if (state.celula[i].acsr.tipo == kAccessoryRadialPorous) {
        blackOilSourceRadialPorous(state, source, fluF, i, temperatureHigh, temperatureLow);
    } else if (state.celula[i].acsr.tipo == kAccessoryPorous2D) {
        blackOilSourcePorous2D(state, source, fluF, i, temperatureHigh, temperatureLow);
    } else if (state.celula[i].acsr.tipo == kAccessoryRecirculationUpstream ||
               state.celula[i].acsr.tipo == kAccessoryRecirculationDownstream) {
        blackOilSourceRecirculation(state, source, fluF, i, temperatureHigh, temperatureLow);
    } else if ((fabs(source.dissolvedGas) > (*state.vg1dSP).localtiny &&
                state.celula[i].acsr.tipo != kAccessoryLiquidInjection &&
                state.celula[i].acsr.tipo != kAccessoryInflowPerformance &&
                state.celula[i].acsr.tipo != kAccessoryLeak &&
                state.celula[i].acsr.tipo != kAccessoryRadialPorous &&
                state.celula[i].acsr.tipo != kAccessoryPorous2D) ||
               (fabs(source.freeGas) > (*state.vg1dSP).localtiny &&
                state.celula[i].acsr.tipo != kAccessoryGasInjection &&
                state.celula[i].acsr.tipo != kAccessoryLiquidInjection &&
                state.celula[i].acsr.tipo != kAccessoryInflowPerformance &&
                state.celula[i].acsr.tipo != kAccessoryLeak &&
                state.celula[i].acsr.tipo != kAccessoryRadialPorous &&
                state.celula[i].acsr.tipo != kAccessoryPorous2D)) {
        blackOilSourceCellFluid(state, source, i, temperatureHigh, temperatureLow);
    }
    source.freeGas *= (source.razdgl / (source.rhogST));

    if (source.stockTankQuality > 1. - 1e-15) {
        source.dissolvedGas = 0.;
        source.deadOil = 0.;
        source.water = 0.;
    }
}

void prepareBlackOilStockTankBalances(const FluidTrackingState &state, const BlackOilFace &left,
                                      const BlackOilFace &right, const BlackOilCell &cell,
                                      const BlackOilSource &source, BlackOilBalance &balance, double dx,
                                      double flowArea, int i, double dt) {
    balance.MultOe = 0.;
    if (state.celula[i].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        balance.MultOe = state.celula[i].QL * (1 - left.betI) * (1 - left.bsw) * left.razdgd *
                         left.solutionGasRatio / left.oilVolumeFactor;
    balance.MultOd = 0.;
    if (state.celula[i + 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        balance.MultOd = state.celula[i + 1].QL * (1 - right.betI) * (1 - right.bsw) * right.razdgd *
                         right.solutionGasRatio / right.oilVolumeFactor;
    balance.MultGe = (state.celula[i].MC - state.celula[i].Mliqini) * left.razdgl / (left.rhogST);
    balance.MultGd = (state.celula[i + 1].MC - state.celula[i + 1].Mliqini) * right.razdgl / (right.rhogST);
    balance.volleveFim = (((1 - cell.liquidHoldup) * cell.rhog * cell.razdgl / (cell.rhogST)) +
                          cell.liquidHoldup * (1 - cell.complementaryFraction) * (1. - cell.bsw) *
                              cell.solutionGasRatio * cell.razdgd / (cell.oilVolumeFactor));
    if (balance.volleveFim < 1e-15)
        balance.volleveFim = 0.;
    balance.residuo = (balance.volleveFim - state.celula[i].VolLeveST) * flowArea / dt +
                      (balance.MultOd - balance.MultOe) / dx + (balance.MultGd - balance.MultGe) / dx -
                      (source.dissolvedGas / dx + source.freeGas / dx);
    balance.volpesFim =
        cell.liquidHoldup * (1 - cell.complementaryFraction) * (1 - cell.bsw) / cell.oilVolumeFactor;
    balance.volaguaFim = cell.liquidHoldup * (1 - cell.complementaryFraction) * cell.bsw;
    balance.MultPe = 0.;
    balance.MultPd = 0.;
    balance.residuoP = 0.;
    balance.MultAe = 0.;
    balance.MultAd = 0.;
}

void publishBlackOilCellProperties(const FluidTrackingState &state, int i, Vcr<double> &rgo, Vcr<double> &dg,
                                   Vcr<double> &yco2, Vcr<double> &API, Vcr<double> &BSW, Vcr<double> &denag,
                                   Vcr<double> &VISCL, Vcr<double> &VISCH, double temperatureHigh,
                                   double tL) {
    if (state.trackRGO > 0 && !usesSaturationTableGasOilRatio(state.celula[i].flui))
        state.celula[i].flui.RGO = rgo[i];
    if (state.trackDeng > 0 && state.arq.flashCompleto == 0) {
        state.celula[i].flui.Deng = dg[i];
        if ((state.celula[i].flui.Deng > 5 || state.celula[i].flui.Deng < 0) && i > 0)
            state.celula[i].flui.Deng = state.celula[i - 1].flui.Deng;
        state.celula[i].flui.yco2 = yco2[i];
    }
    if (hasMultipleFluidsOrNetwork(state)) {
        state.celula[i].flui.BSW = BSW[i];
        state.celula[i].flui.Denag = denag[i];
        if (state.arq.flashCompleto == 0) {
            state.celula[i].flui.API = API[i];
            state.celula[i].flui.LVisL = VISCL[i];
            state.celula[i].flui.LVisH = VISCH[i];
            state.celula[i].flui.TempL = tL;
            state.celula[i].flui.TempH = temperatureHigh;
        }
    }
    if (state.arq.flashCompleto == 0)
        state.celula[i].flui.RenovaFluido();
    correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
}

void updateBlackOilOutletProperties(const FluidTrackingState &state, const ProFlu &fluiRev, Vcr<double> &rgo,
                                    Vcr<double> &dg, Vcr<double> &yco2, Vcr<double> &API, Vcr<double> &BSW,
                                    Vcr<double> &denag, Vcr<double> &VISCL, Vcr<double> &VISCH,
                                    double temperatureHigh, double tL) {
    if ((*state.vg1dSP).chaverede == 0 || state.noextremo == 1 ||
        state.celula[state.ncel].Mliqini > -(*state.vg1dSP).localtiny) {
        if (state.trackRGO > 0 && !usesSaturationTableGasOilRatio(state.celula[state.ncel].flui))
            state.celula[state.ncel].flui.RGO = rgo[state.ncel - 1];
        if (state.trackDeng > 0 && state.arq.flashCompleto == 0) {
            state.celula[state.ncel].flui.Deng = dg[state.ncel - 1];
            state.celula[state.ncel].flui.yco2 = yco2[state.ncel - 1];
        }
        if (hasMultipleFluidsOrNetwork(state)) {
            state.celula[state.ncel].flui.BSW = BSW[state.ncel - 1];
            state.celula[state.ncel].flui.Denag = denag[state.ncel - 1];
            if (state.arq.flashCompleto == 0) {
                state.celula[state.ncel].flui.API = API[state.ncel - 1];
                state.celula[state.ncel].flui.LVisL = VISCL[state.ncel - 1];
                state.celula[state.ncel].flui.LVisH = VISCH[state.ncel - 1];
                state.celula[state.ncel].flui.TempL = tL;
                state.celula[state.ncel].flui.TempH = temperatureHigh;
            }
        }
    } else {
        state.celula[state.ncel].flui.RGO = fluiRev.RGO;
        state.celula[state.ncel].flui.Deng = fluiRev.Deng;
        state.celula[state.ncel].flui.yco2 = fluiRev.yco2;
        state.celula[state.ncel].flui.API = fluiRev.API;
        state.celula[state.ncel].flui.BSW = fluiRev.BSW;
        state.celula[state.ncel].flui.Denag = fluiRev.Denag;
        state.celula[state.ncel].flui.LVisL = fluiRev.LVisL;
        state.celula[state.ncel].flui.LVisH = fluiRev.LVisH;
        state.celula[state.ncel].flui.TempL = fluiRev.TempL;
        state.celula[state.ncel].flui.TempH = fluiRev.TempH;
    }
    if (state.arq.flashCompleto == 0)
        state.celula[state.ncel].flui.RenovaFluido();
    if (state.arq.corrDeng == 0) {
        state.celula[state.ncel].flui.rDgD = 1.;
        state.celula[state.ncel].flui.rDgL = 1.;
        state.celula[state.ncel].flui.PCis = state.celula[state.ncel].flui.PC;
        state.celula[state.ncel].flui.TCis = state.celula[state.ncel].flui.TC;
    } else {
        state.celula[state.ncel].flui.razDegD(state.celula[state.ncel].pres,
                                                 state.celula[state.ncel].temp);
        state.celula[state.ncel].flui.rzDegL(state.celula[state.ncel].pres,
                                                state.celula[state.ncel].temp);
        state.celula[state.ncel].flui.PcTcIS();
    }
}

void publishPhaseCellProperties(const FluidTrackingState &state, ProFlu *fluC, int i, Vcr<double> &BSW,
                                Vcr<double> &denag, Vcr<double> &VISCL, Vcr<double> &VISCH,
                                double temperatureHigh, double temperatureLow) {
    if (hasProductionFluidOrNetwork(state)) {
        state.celula[i].flui = fluC[i];
        if (hasMultipleFluidsOrNetwork(state)) {
            state.celula[i].flui.BSW = BSW[i];
            state.celula[i].flui.Denag = denag[i];
            state.celula[i].flui.LVisL = VISCL[i];
            state.celula[i].flui.LVisH = VISCH[i];
            state.celula[i].flui.TempL = temperatureLow;
            state.celula[i].flui.TempH = temperatureHigh;
        }
    }
}

void updatePhaseOutletProperties(const FluidTrackingState &state, const ProFlu &fluiRev, Vcr<double> &BSW,
                                 Vcr<double> &denag, Vcr<double> &VISCL, Vcr<double> &VISCH,
                                 double temperatureHigh, double tL) {
    if ((*state.vg1dSP).chaverede == 0 || state.noextremo == 1 ||
        state.celula[state.ncel].Mliqini > -(*state.vg1dSP).localtiny) {
        if (hasProductionFluidOrNetwork(state)) {
            state.celula[state.ncel].flui = state.celula[state.ncel - 1].flui;
            if (hasMultipleFluidsOrNetwork(state)) {
                state.celula[state.ncel].flui.BSW = BSW[state.ncel - 1];
                state.celula[state.ncel].flui.Denag = denag[state.ncel - 1];
                state.celula[state.ncel].flui.LVisL = VISCL[state.ncel - 1];
                state.celula[state.ncel].flui.LVisH = VISCH[state.ncel - 1];
                state.celula[state.ncel].flui.TempL = tL;
                state.celula[state.ncel].flui.TempH = temperatureHigh;
            }
        }
    } else {
        state.celula[state.ncel].flui = fluiRev;
    }
}

void refreshPhaseSourceComposition(const FluidTrackingState &state, ProFlu &fluid, const double &pressure,
                                   const double &temperature) {
    if (fluid.dCalculatedBeta < 0. || fluid.dCalculatedBeta > 1.)
        fluid.atualizaPropComp(pressure, temperature, -1, NULL, NULL, state.arq.pocinjec);
    else
        fluid.atualizaPropComp(pressure, temperature, fluid.dCalculatedBeta, fluid.oCalculatedLiqComposition,
                               fluid.oCalculatedVapComposition, state.arq.pocinjec);
}

void readPhaseSourceLiquidQuality(const FluidTrackingState &state, PhaseSource &source, const ProFlu &fluF,
                                  int i) {
    double sourceOilVolumeFactor = fluF.BOFunc(state.celula[i].pres, state.celula[i].temp);
    double sourceWaterVolumeFactor = fluF.BAFunc(state.celula[i].pres, state.celula[i].temp);
    double sourceWaterCut =
        fluF.BSW * sourceWaterVolumeFactor /
        (sourceOilVolumeFactor + sourceWaterVolumeFactor * fluF.BSW - fluF.BSW * sourceOilVolumeFactor);
    double sourceOilDensity = fluF.MasEspoleo(state.celula[i].pres, state.celula[i].temp);
    double sourceWaterDensity = fluF.MasEspAgua(state.celula[i].pres, state.celula[i].temp);
    source.tit = (1 - sourceWaterCut) * sourceOilDensity /
                 ((1 - sourceWaterCut) * sourceOilDensity + sourceWaterCut * sourceWaterDensity);
}

void preparePhaseFacesAndCellWeight(const FluidTrackingState &state, PhaseFace &left, PhaseFace &right,
                                    PhaseCell &cell, int i, double tH, double tL,
                                    int ncomp) {
    upwindLeftFacePhaseLiquidProperties(state, left, i, tH, tL);
    if (left.oilVolumeFactor < 1e-15)
        left.oilVolumeFactor = 1e-15;

    right.betI = state.celula[i].betPigD;
    preparePhaseLiquidFace(right, state.celula[i].flui, state.celula[i].pres, state.celula[i].temp,
                           tH, tL);

    if (state.celula[i + 1].QL < 0.) {
        right.betI = state.celula[i + 1].betPigE;
        preparePhaseLiquidFace(right, state.celula[i + 1].flui, state.celula[i + 1].pres,
                               state.celula[i + 1].temp, tH, tL);
    }
    if (right.oilVolumeFactor < 1e-15)
        right.oilVolumeFactor = 1e-15;
    left.vazMasLiq = state.celula[i].Mliqini;
    right.vazMasLiq = state.celula[i + 1].Mliqini;
    left.vazMasGas = state.celula[i].MC - state.celula[i].Mliqini;
    right.vazMasGas = state.celula[i + 1].MC - state.celula[i + 1].Mliqini;
    cell.pesoMol = 0.;
    for (int kfrac = 0; kfrac < ncomp; kfrac++) {
        cell.pesoMol += state.celula[i].flui.masMol[kfrac] * state.celula[i].flui.fracMol[kfrac];
    }
}

void preparePhaseMixtureSource(const FluidTrackingState &state, PhaseSource &source, ProFlu &fluF, int i,
                               int ncomp) {
    source.dissolvedGas = state.celula[i].fontemassLR;
    source.freeGas = state.celula[i].fontemassGR;
    source.deadOil = state.celula[i].fontemassLR;
    source.water = state.celula[i].fontemassLR;

    readPhaseSourceFluid(state, source, fluF, i);

    source.pesoMol = 0;
    for (int j = 0; j < ncomp; j++) {
        source.pesoMol += fluF.masMol[j] * fluF.fracMol[j];
    }
    source.dissolvedGas *= source.tit;
}

void updatePhaseMoleInventory(const FluidTrackingState &state, const PhaseCell &cell, ProFlu *fluC, int i) {
    PhaseTransported transported;
    transported.betIV = state.celula[i].bet;
    transported.solutionGasRatio = state.celula[i].flui.RS(state.celula[i].pres, state.celula[i].temp);
    transported.oilVolumeFactor =
        state.celula[i].flui.BOFunc(state.celula[i].pres, state.celula[i].temp, transported.solutionGasRatio);
    transported.waterVolumeFactor = state.celula[i].flui.BAFunc(state.celula[i].pres, state.celula[i].temp);
    transported.bswV =
        state.celula[i].flui.BSW * transported.waterVolumeFactor /
        (transported.oilVolumeFactor + transported.waterVolumeFactor * state.celula[i].flui.BSW -
         state.celula[i].flui.BSW * transported.oilVolumeFactor);
    transported.rhoOVol = state.celula[i].flui.MasEspoleo(state.celula[i].pres, state.celula[i].temp);
    transported.rhoWVol = state.celula[i].flui.MasEspAgua(state.celula[i].pres, state.celula[i].temp);
    transported.titVol =
        (1 - transported.bswV) * transported.rhoOVol /
        ((1 - transported.bswV) * transported.rhoOVol + transported.bswV * transported.rhoWVol);
    state.celula[i].nMol = (fluC[i].MasEspLiq(state.celula[i].pres, state.celula[i].temp) *
                               (1. - state.celula[i].alf) * (1. - transported.betIV) * transported.titVol +
                           fluC[i].MasEspGas(state.celula[i].pres, state.celula[i].temp) * state.celula[i].alf) *
                          state.celula[i].duto.area * state.celula[i].dx / cell.pesoMol;
    fluC[i].Pmol = cell.pesoMol;
}

void transportPhaseLiquidProperties(const FluidTrackingState &state, const PhaseFace &left,
                                    const PhaseFace &right, PhaseCell &cell, PhaseSource &source,
                                    ProFlu &fluF, int i, Vcr<double> &BSW, Vcr<double> &denag,
                                    Vcr<double> &VISCL, Vcr<double> &VISCH, double tH,
                                    double tL, double dx, double at, double dt) {
    cell.liquidHoldup = 1. - state.celula[i].alf;
    cell.complementaryFraction = state.celula[i].bet;

    cell.solutionGasRatio = state.celula[i].flui.RS(state.celula[i].pres, state.celula[i].temp);
    cell.oilVolumeFactor =
        state.celula[i].flui.BOFunc(state.celula[i].pres, state.celula[i].temp, cell.solutionGasRatio);
    cell.waterVolumeFactor = state.celula[i].flui.BAFunc(state.celula[i].pres, state.celula[i].temp);
    cell.bsw = state.celula[i].flui.BSW * cell.waterVolumeFactor /
               (cell.oilVolumeFactor + cell.waterVolumeFactor * state.celula[i].flui.BSW -
                state.celula[i].flui.BSW * cell.oilVolumeFactor);

    cell.BSWini = state.celula[i].flui.BSW;
    source.BSW = state.celula[i].flui.BSW;
    cell.denagini = state.celula[i].flui.Denag;
    source.denag = state.celula[i].flui.Denag;
    cell.viscLini = state.celula[i].flui.VisOM(tL);
    cell.viscHini = state.celula[i].flui.VisOM(tH);
    source.viscL = cell.viscLini;
    source.viscH = cell.viscHini;

    phaseSourceStandardRatesByAccessory(state, source, fluF, i, tH, tL);
    if (source.tit > 1. - 1e-15) {
        source.dissolvedGas = 0.;
        source.deadOil = 0.;
        source.water = 0.;
    }

    PhaseBalance balance;
    balance.volpesFim =
        cell.liquidHoldup * (1 - cell.complementaryFraction) * (1 - cell.bsw) / cell.oilVolumeFactor;
    balance.volaguaFim =
        cell.liquidHoldup * (1 - cell.complementaryFraction) * cell.bsw / cell.oilVolumeFactor;
    balance.residuoP = 0.;
    balance.residuoA = 0.;
    transportPhaseVolumesAndViscosities(state, left, right, cell, source, balance, dx, at, i, BSW,
                                        denag, VISCL, VISCH, dt);
    state.celula[i].VolPesaST = balance.volpesFim - 0. * balance.residuoP * dt / at;
    state.celula[i].VolAguaST = balance.volaguaFim - 0. * balance.residuoA * dt / at;
}

void prepareLiquidFaceTransport(PhaseFace &face, const ProFlu &fluid, const ProFluCol &complementaryFluid,
                                const double &pressure, const double &temperature,
                                const double &liquidVolumeFlow, const double &voidFraction,
                                Vcr<double> &fractions, int ncomp) {
    double fwV = face.bsw;
    double rhoOV = fluid.MasEspoleo(pressure, temperature);
    double rhoWV = fluid.MasEspAgua(pressure, temperature);
    double titLocal = fluid.FracMass(pressure, temperature);
    face.titV = (1 - fwV) * rhoOV / ((1 - fwV) * rhoOV + fwV * rhoWV);
    face.vazMasLiq -= face.betI * liquidVolumeFlow * complementaryFluid.MasEspFlu(pressure, temperature);
    face.vazMasLiq *= face.titV;
    face.pesoMolO = 0;
    vector<double> fracMolFase(ncomp);
    normalizePhaseFractions(fracMolFase, fluid.oCalculatedLiqComposition, ncomp);
    for (int kfrac = 0; kfrac < ncomp; kfrac++) {
        fractions[kfrac] = fracMolFase[kfrac];
        face.pesoMolO += fluid.masMol[kfrac] * fracMolFase[kfrac];
    }
    if (face.pesoMolO < 1e-3 || titLocal > 1. - 1e-3 || voidFraction > 1. - 1e-3) {
        face.pesoMolO = 0;
        for (int kfrac = 0; kfrac < ncomp; kfrac++) {
            fractions[kfrac] = fluid.fracMol[kfrac];
            face.pesoMolO += fluid.masMol[kfrac] * fluid.fracMol[kfrac];
        }
    }
}

void prepareVapourFaceComposition(PhaseFace &face, const ProFlu &fluid, const double &pressure,
                                  const double &temperature, const double &voidFraction,
                                  Vcr<double> &fractions, int ncomp) {
    face.pesoMolG = 0;
    double titLocal = fluid.FracMass(pressure, temperature);
    vector<double> fracMolFase(ncomp);
    normalizePhaseFractions(fracMolFase, fluid.oCalculatedVapComposition, ncomp);
    for (int kfrac = 0; kfrac < ncomp; kfrac++) {
        fractions[kfrac] = fracMolFase[kfrac];
        face.pesoMolG += fluid.masMol[kfrac] * fracMolFase[kfrac];
    }
    if (face.pesoMolG < 1e-3 || titLocal < 1e-3 || voidFraction < 1e-3) {
        face.pesoMolG = 0;
        for (int kfrac = 0; kfrac < ncomp; kfrac++) {
            fractions[kfrac] = fluid.fracMol[kfrac];
            face.pesoMolG += fluid.masMol[kfrac] * fluid.fracMol[kfrac];
        }
    }
}

void copyMixtureFaceComposition(PhaseFace &face, const ProFlu &fluid, Vcr<double> &fractions, int ncomp) {
    face.pesoMol = 0;
    for (int kfrac = 0; kfrac < ncomp; kfrac++) {
        fractions[kfrac] = fluid.fracMol[kfrac];
        face.pesoMol += fluid.masMol[kfrac] * fluid.fracMol[kfrac];
    }
}

} // namespace

void transportBlackOilProperties(const FluidTrackingState &state, ProFlu fluiRev) {
    Vcr<double> rgo(state.ncel);
    Vcr<double> dg(state.ncel);
    Vcr<double> yco2(state.ncel);
    Vcr<double> API(state.ncel);
    Vcr<double> BSW(state.ncel);
    Vcr<double> denag(state.ncel);
    Vcr<double> VISCL(state.ncel);
    Vcr<double> VISCH(state.ncel);
    double dt = state.celula[1].dt;
    double tL;
    if (state.arq.flashCompleto == 1 && (state.arq.tabent.tmin - 0) > (*state.vg1dSP).localtiny)
        tL = state.arq.tabent.tmin + 0.1;
    else
        tL = 0.;
    double temperatureHigh;
    if (state.arq.flashCompleto == 1 && (70 - state.arq.tabent.tmax) > (*state.vg1dSP).localtiny)
        temperatureHigh = state.arq.tabent.tmax - 0.1;
    else
        temperatureHigh = 70.;
    int imin = 1;
    if ((*state.vg1dSP).chaverede != 0 &&
        (state.celula[0].acsr.tipo == kAccessoryMultipleSource || state.arq.ConContEntrada > 0))
        imin = 0;
    if (state.celula[0].acsr.tipo == kAccessoryRadialPorous &&
        (state.celula[0].fontemassCR + state.celula[0].fontemassGR + state.celula[0].fontemassLR) > 0.)
        state.celula[0].flui.BSW = state.celula[0].acsr.radialPoro.BSW;
    else if (state.celula[0].acsr.tipo == kAccessoryPorous2D &&
             (state.celula[0].fontemassCR + state.celula[0].fontemassGR + state.celula[0].fontemassLR) > 0.)
        state.celula[0].flui.BSW = state.celula[0].acsr.poroso2D.dados.transfer.BSW;
#pragma omp parallel for num_threads((*state.vg1dSP).ntrd)
    for (int i = imin; i < state.ncel; i++) {
        transportCellBlackOilProperties(state, i, rgo, dg, yco2, API, BSW, denag, VISCL, VISCH,
                                        temperatureHigh, tL, dt);
    }
    for (int i = imin; i <= state.ncel - 1; i++) {
        publishBlackOilCellProperties(state, i, rgo, dg, yco2, API, BSW, denag, VISCL, VISCH, temperatureHigh,
                                      tL);
    }

    updateBlackOilOutletProperties(state, fluiRev, rgo, dg, yco2, API, BSW, denag, VISCL, VISCH,
                                   temperatureHigh, tL);
}

namespace {

void normalizePhaseFractions(std::vector<double> &fracMolFase, double *fracMolOriginal, int npseudo) {
    for (int kfrac = 0; kfrac < npseudo; kfrac++) {
        fracMolFase[kfrac] = fracMolOriginal[kfrac];
    }
    // Find the smallest value
    double menorFracFase = fracMolFase[0];
    for (int kfrac = 1; kfrac < npseudo; kfrac++) {
        if (menorFracFase > fracMolFase[kfrac]) {
            menorFracFase = fracMolFase[kfrac];
        }
    }
    menorFracFase = 0.;

    // Subtract the smallest value
    for (int kfrac = 0; kfrac < npseudo; kfrac++) {
        fracMolFase[kfrac] -= menorFracFase;
    }

    // Compute the total sum
    double fracTotFase = 0.;
    for (int kfrac = 0; kfrac < npseudo; kfrac++) {
        fracTotFase += fracMolFase[kfrac];
    }

    // Normalise
    if (fracTotFase > 0) {
        for (int kfrac = 0; kfrac < npseudo; kfrac++) {
            fracMolFase[kfrac] /= fracTotFase;
        }
    }
}

void transportPhaseVolumesAndViscosities(const FluidTrackingState &state, const PhaseFace &left,
                                         const PhaseFace &right, const PhaseCell &cell,
                                         const PhaseSource &source, PhaseBalance &balance, double dx,
                                         double flowArea, int i, Vcr<double> &BSW, Vcr<double> &denag,
                                         Vcr<double> &VISCL, Vcr<double> &VISCH, double dt) {
    computePhaseLiquidVolumeBalances(state, left, right, source, balance, dx, flowArea, i, dt);
    if ((state.arq.nfluP > 1) || (*state.vg1dSP).chaverede != 0) {
        if (((balance.volpesFim > 1e-3) &&
             (source.deadOil > 0 || (balance.MultPd < 0 || balance.MultPe > 0))) &&
            state.arq.nfluP > 0) {
            VISCL[i] = (dt * (source.viscL * source.deadOil / dx + 1. * cell.viscLini * balance.residuoP -
                              (right.viscL * balance.MultPd - left.viscL * balance.MultPe) / dx) +
                        cell.viscLini * state.celula[i].VolPesaST * flowArea) /
                       (balance.volpesFim * flowArea - 0. * balance.residuoP * dt);
            VISCH[i] = (dt * (source.viscH * source.deadOil / dx + 1. * cell.viscHini * balance.residuoP -
                              (right.viscH * balance.MultPd - left.viscH * balance.MultPe) / dx) +
                        cell.viscHini * state.celula[i].VolPesaST * flowArea) /
                       (balance.volpesFim * flowArea - 0. * balance.residuoP * dt);
        } else {
            VISCL[i] = cell.viscLini;
            VISCH[i] = cell.viscHini;
        }
    }
    if (hasMultipleFluidsOrNetwork(state)) {
        if (((balance.volaguaFim + balance.volpesFim) > 1e-3) &&
            ((source.deadOil > 0 || source.water > 0) ||
             ((balance.MultPd < 0 || balance.MultPe > 0) || (balance.MultAd < 0 || balance.MultAe > 0)))) {
            BSW[i] = (dt * (source.BSW * (source.water + source.deadOil) / dx +
                            1. * cell.BSWini * (balance.residuoA + balance.residuoP) -
                            (right.BSW * (balance.MultAd + balance.MultPd) -
                             left.BSW * (balance.MultAe + balance.MultPe)) /
                                dx) +
                      cell.BSWini * (state.celula[i].VolAguaST + state.celula[i].VolPesaST) * flowArea) /
                     ((balance.volaguaFim + balance.volpesFim) * flowArea -
                      0. * dt * (balance.residuoA + balance.residuoP));
            denag[i] = (dt * (source.denag * (source.water) / dx + 1. * cell.denagini * (balance.residuoA) -
                              (right.denag * (balance.MultAd) - left.denag * (balance.MultAe)) / dx) +
                        cell.denagini * (state.celula[i].VolAguaST) * flowArea) /
                       ((balance.volaguaFim) * flowArea - 0. * dt * (balance.residuoA));
            if (BSW[i] < 0.)
                BSW[i] = 0.;
            else if (BSW[i] > 1.)
                BSW[i] = 1.;
            else if (isnan(BSW[i]))
                BSW[i] = cell.BSWini;
            if (denag[i] < 1.)
                denag[i] = 1.;
            else if (isnan(denag[i]))
                denag[i] = cell.denagini;
        } else
            BSW[i] = cell.BSWini;
        denag[i] = cell.denagini;
    }
}

void phaseSourceStandardRatesByAccessory(const FluidTrackingState &state, PhaseSource &source, ProFlu &fluF,
                                         int i, double tH, double tL) {
    if (state.celula[i].acsr.tipo == kAccessoryLiquidInjection) {
        double rsF =
            state.celula[i].acsr.injl.FluidoPro.RS(state.celula[i].pres, state.celula[i].temp) *
            (6.29 / 35.31467);
        if (hasProductionFluidOrNetwork(state)) {
            convertPhaseInjectionRates(state, source, state.celula[i].acsr.injl.FluidoPro,
                                       rsF, tH, tL);
        }
    } else if (state.celula[i].acsr.tipo == kAccessoryMultipleSource) {
        double rsF =
            state.celula[i].acsr.injm.FluidoPro.RS(state.celula[i].pres, state.celula[i].temp) *
            (6.29 / 35.31467);
        if (hasProductionFluidOrNetwork(state)) {
            convertPhaseInjectionRates(state, source, state.celula[i].acsr.injm.FluidoPro,
                                       rsF, tH, tL);
            source.denag = state.celula[i].acsr.injl.FluidoPro.Denag;
        }
    } else if (state.celula[i].acsr.tipo == kAccessoryInflowPerformance) {
        double rsF =
            state.celula[i].acsr.ipr.FluidoPro.RS(state.celula[i].pres, state.celula[i].temp) *
            (6.29 / 35.31467);
        if (hasProductionFluidOrNetwork(state)) {
            convertPhasePorousRates(state, source, state.celula[i].acsr.ipr.FluidoPro,
                                    state.celula[i].acsr.ipr.FluidoPro.BSW, rsF,
                                    tH, tL);
        }
    } else if (state.celula[i].acsr.tipo == kAccessoryLeak) {

        double rsF = fluF.RS(state.celula[i].pres, state.celula[i].temp) *
                                        (6.29 / 35.31467);
        if (hasProductionFluidOrNetwork(state)) {
            double bswaux = fluF.BSW;
            double contrabsw = 1. - bswaux;
            if (contrabsw <= (*state.vg1dSP).localtiny)
                contrabsw = 0.9 * (*state.vg1dSP).localtiny;
            double rhoPSTF;
            if (contrabsw > (*state.vg1dSP).localtiny)
                rhoPSTF = (1000 * 141.5 / (131.5 + fluF.API)) + (bswaux / contrabsw) * 1000 * fluF.Denag +
                          fluF.Deng * kAirDensityAtStandardConditions * rsF;
            else
                rhoPSTF = 1000 * fluF.Denag;
            if (contrabsw > (*state.vg1dSP).localtiny) {
                source.deadOil *= (1. / rhoPSTF);
                source.water *= ((bswaux / contrabsw) / rhoPSTF);
            } else {
                source.deadOil = 0.;
                source.water *= (1 / (fluF.BSW * 1000 * fluF.Denag));
            }
            source.BSW = fluF.BSW;
            source.denag = fluF.Denag;
            source.viscL = fluF.VisOM(tL);
            source.viscH = fluF.VisOM(tH);
        }
    } else if (state.celula[i].acsr.tipo == kAccessoryRadialPorous) {
        double rsF =
            state.celula[i].acsr.radialPoro.flup.RS(state.celula[i].pres, state.celula[i].temp) *
            (6.29 / 35.31467);
        if (hasProductionFluidOrNetwork(state)) {
            convertPhasePorousRates(state, source, state.celula[i].acsr.radialPoro.flup,
                                    state.celula[i].acsr.radialPoro.BSW, rsF,
                                    tH, tL);
        }
    } else if (state.celula[i].acsr.tipo == kAccessoryPorous2D) {
        double rsF =
            state.celula[i].acsr.poroso2D.dados.flup.RS(state.celula[i].pres, state.celula[i].temp) *
            (6.29 / 35.31467);
        if (hasProductionFluidOrNetwork(state)) {
            convertPhasePorousRates(state, source, state.celula[i].acsr.poroso2D.dados.flup,
                                    state.celula[i].acsr.poroso2D.dados.transfer.BSW, rsF,
                                    tH, tL);
        }
    } else if (state.celula[i].acsr.tipo == kAccessoryRecirculationUpstream ||
               state.celula[i].acsr.tipo == kAccessoryRecirculationDownstream) {

            double rsF = fluF.RS(state.celula[i].pres, state.celula[i].temp) * (6.29 / 35.31467);
            if (state.arq.nfluP > 0 || (*state.vg1dSP).chaverede != 0) {
                double bswaux = fluF.BSW;
                double contrabsw = 1. - bswaux;
                if (contrabsw <= (*state.vg1dSP).localtiny)
                    contrabsw = 0.9 * (*state.vg1dSP).localtiny;
                double rhoPSTF;
                if (contrabsw > (*state.vg1dSP).localtiny)
                    rhoPSTF = (1000 * 141.5 / (131.5 + fluF.API)) + (bswaux / contrabsw) * 1000 * fluF.Denag + fluF.Deng * 1.225 * rsF;
                else
                    rhoPSTF = 1000 * fluF.Denag;
                if (contrabsw > (*state.vg1dSP).localtiny) {
                    source.deadOil *= (1. / rhoPSTF);
                    source.water *= ((bswaux / contrabsw) / rhoPSTF);
                } else {
                    source.deadOil = 0.;
                    source.water *= (1 / (fluF.BSW * 1000 * fluF.Denag));
                }
                source.BSW = fluF.BSW;
                source.denag = fluF.Denag;
                source.viscL = 0 * 30 + 1 * fluF.VisOM(tL);
                source.viscH = 0 * 20 + 1 * fluF.VisOM(tH);
            }
        
    } else if ((fabs(source.dissolvedGas) > (*state.vg1dSP).localtiny &&
                state.celula[i].acsr.tipo != kAccessoryLiquidInjection &&
                state.celula[i].acsr.tipo != kAccessoryInflowPerformance &&
                state.celula[i].acsr.tipo != kAccessoryLeak &&
                state.celula[i].acsr.tipo != kAccessoryRadialPorous &&
                state.celula[i].acsr.tipo != kAccessoryPorous2D) ||
               (fabs(source.freeGas) > (*state.vg1dSP).localtiny &&
                state.celula[i].acsr.tipo != kAccessoryGasInjection &&
                state.celula[i].acsr.tipo != kAccessoryLiquidInjection &&
                state.celula[i].acsr.tipo != kAccessoryInflowPerformance &&
                state.celula[i].acsr.tipo != kAccessoryLeak &&
                state.celula[i].acsr.tipo != kAccessoryRadialPorous &&
                state.celula[i].acsr.tipo != kAccessoryPorous2D)) {
        if (state.celula[i].acsr.tipo == kAccessoryChoke ||
            state.celula[i].acsr.tipo == kAccessoryVolumetricPump) {
            (void)(state.celula[i].flui.RS(state.celula[i].pres, state.celula[i].temp) *
                   (6.29 / 35.31467));
            if (hasProductionFluidOrNetwork(state)) {
                double rhoPSTF =
                    (1 - state.celula[i].flui.BSW) * (1000 * 141.5 / (131.5 + state.celula[i].flui.API)) +
                    state.celula[i].flui.BSW * 1000 * state.celula[i].flui.Denag;
                source.deadOil *= ((1 - state.celula[i].flui.BSW) / rhoPSTF);
                source.water *= (state.celula[i].flui.BSW / rhoPSTF);
                source.BSW = state.celula[i].flui.BSW;
                source.denag = fluF.Denag;
                source.viscL = state.celula[i].flui.VisOM(tL);
                source.viscH = state.celula[i].flui.VisOM(tH);
            }
        } else if ((*state.celula[i].acsrL).tipo == kAccessoryChoke ||
                   (*state.celula[i].acsrL).tipo == kAccessoryVolumetricPump) {
            if (i > 0) {
                (void)(state.celula[i - 1].flui.RS(state.celula[i].pres, state.celula[i].temp) *
                       (6.29 / 35.31467));
                if (hasProductionFluidOrNetwork(state)) {
                    double rhoPSTF = (1 - state.celula[i - 1].flui.BSW) *
                                         (1000 * 141.5 / (131.5 + state.celula[i - 1].flui.API)) +
                                     state.celula[i - 1].flui.BSW * 1000 * state.celula[i - 1].flui.Denag;
                    source.deadOil *= ((1 - state.celula[i - 1].flui.BSW) / rhoPSTF);
                    source.water *= (state.celula[i - 1].flui.BSW / rhoPSTF);
                    source.BSW = state.celula[i - 1].flui.BSW;
                    source.denag = state.celula[i - 1].flui.Denag;
                    source.viscL = state.celula[i - 1].flui.VisOM(tL);
                    source.viscH = state.celula[i - 1].flui.VisOM(tH);
                }
            } else {
                (void)(state.celula[i].flui.RS(state.celula[i].pres, state.celula[i].temp) *
                       (6.29 / 35.31467));
                if (hasProductionFluidOrNetwork(state)) {
                    double rhoPSTF =
                        (1 - state.celula[i].flui.BSW) * (1000 * 141.5 / (131.5 + state.celula[i].flui.API)) +
                        state.celula[i].flui.BSW * 1000 * state.celula[i].flui.Denag;
                    source.deadOil *= ((1 - state.celula[i].flui.BSW) / rhoPSTF);
                    source.water *= (state.celula[i].flui.BSW / rhoPSTF);
                    source.BSW = state.celula[i].flui.BSW;
                    source.denag = state.celula[i - 1].flui.Denag;
                    source.viscL = state.celula[i].flui.VisOM(tL);
                    source.viscH = state.celula[i].flui.VisOM(tH);
                }
            }
        }
    }
}

void solveCellPhaseMolarFractions(const FluidTrackingState &state, const PhaseFace &left,
                                  const PhaseFace &right, PhaseCell &cell, const PhaseSource &source,
                                  int limCorrige, ProFlu &fluF, int i, Vcr<double> &fracMol0,
                                  Vcr<double> &fracMol1, double dt, ProFlu *fluC, int ncomp) {
    PhaseTransported transported;
    for (int corrige = 0; corrige < limCorrige; corrige++) {

        transported.betIV = state.celula[i].bet;
        transported.solutionGasRatio = fluC[i].RS(state.celula[i].pres, state.celula[i].temp);
        transported.oilVolumeFactor =
            fluC[i].BOFunc(state.celula[i].pres, state.celula[i].temp, transported.solutionGasRatio);
        transported.waterVolumeFactor = fluC[i].BAFunc(state.celula[i].pres, state.celula[i].temp);
        transported.bswV =
            fluC[i].BSW * transported.waterVolumeFactor /
            (transported.oilVolumeFactor + transported.waterVolumeFactor * state.celula[i].flui.BSW -
             state.celula[i].flui.BSW * transported.oilVolumeFactor);
        transported.rhoOVol = fluC[i].MasEspoleo(state.celula[i].pres, state.celula[i].temp);
        transported.rhoWVol = fluC[i].MasEspAgua(state.celula[i].pres, state.celula[i].temp);
        transported.titVol =
            (1 - transported.bswV) * transported.rhoOVol /
            ((1 - transported.bswV) * transported.rhoOVol + transported.bswV * transported.rhoWVol);

        transported.tempMol =
            (fluC[i].MasEspLiq(state.celula[i].pres, state.celula[i].temp) * (1. - state.celula[i].alf) *
                 (1. - transported.betIV) * transported.titVol +
             fluC[i].MasEspGas(state.celula[i].pres, state.celula[i].temp) * state.celula[i].alf) *
            state.celula[i].duto.area * state.celula[i].dx / cell.pesoMol;

        double menorFrac = 0.;
        for (int kfrac = 0; kfrac < ncomp; kfrac++) {

            fluC[i].fracMol[kfrac] =
                (state.celula[i].nMolIni * state.celula[i].flui.fracMol[kfrac] +
                 ((source.dissolvedGas + source.freeGas) * fluF.fracMol[kfrac] / source.pesoMol -
                  (right.vazMasLiq + right.vazMasGas) * fracMol1[kfrac] / right.pesoMol +
                  (left.vazMasLiq + left.vazMasGas) * fracMol0[kfrac] / left.pesoMol) *
                     dt) /
                transported.tempMol;
            if (menorFrac > fluC[i].fracMol[kfrac]) {
                menorFrac = fluC[i].fracMol[kfrac];
            }
        }
        double fracTot = 0.;
        if (menorFrac < 0.) {
            for (int kfrac = 0; kfrac < ncomp; kfrac++)
                fluC[i].fracMol[kfrac] -= menorFrac;
        }
        for (int kfrac = 0; kfrac < ncomp; kfrac++)
            fracTot += fluC[i].fracMol[kfrac];
        for (int kfrac = 0; kfrac < ncomp; kfrac++)
            fluC[i].fracMol[kfrac] /= fracTot;
        cell.pesoMol = 0;
        for (int kfrac = 0; kfrac < ncomp; kfrac++)
            cell.pesoMol += fluC[i].masMol[kfrac] * state.celula[i].flui.fracMol[kfrac];
        if (state.kontaRenovaComp == state.arq.miniTabAtraso ||
            state.arq.miniTabAtraso == 0) {
            fluC[i].atualizaPropCompStandard();
            if (fluC[i].dCalculatedBeta < 0. || fluC[i].dCalculatedBeta > 1.)
                fluC[i].atualizaPropComp(state.celula[i].pres, state.celula[i].temp, -1, NULL, NULL,
                                         state.arq.pocinjec);
            else
                fluC[i].atualizaPropComp(state.celula[i].pres, state.celula[i].temp, fluC[i].dCalculatedBeta,
                                         fluC[i].oCalculatedLiqComposition, fluC[i].oCalculatedVapComposition,
                                         state.arq.pocinjec);
        }
    }
}

void readPhaseSourceFluid(const FluidTrackingState &state, PhaseSource &source, ProFlu &fluF, int i) {
    if (state.celula[i].acsr.tipo == kAccessoryGasInjection) {
        refreshPhaseSourceComposition(state, state.celula[i].acsr.injg.FluidoPro, state.celula[i].pres,
                                      state.celula[i].temp);
        if (state.celula[i].acsr.injg.QGas > 0.)
            fluF = state.celula[i].acsr.injg.FluidoPro;
        else
            fluF = state.celula[i].flui;
        source.tit = 1.;
    } else if (state.celula[i].acsr.tipo == kAccessoryLiquidInjection) {
        refreshPhaseSourceComposition(state, state.celula[i].acsr.injl.FluidoPro, state.celula[i].pres,
                                      state.celula[i].temp);
        if (state.celula[i].acsr.injl.QLiq > 0.)
            fluF = state.celula[i].acsr.injl.FluidoPro;
        else
            fluF = state.celula[i].flui;
        readPhaseSourceLiquidQuality(state, source, fluF, i);
    } else if (state.celula[i].acsr.tipo == kAccessoryInflowPerformance) {
        refreshPhaseSourceComposition(state, state.celula[i].acsr.ipr.FluidoPro, state.celula[i].pres,
                                      state.celula[i].temp);
        if ((state.celula[i].acsr.ipr.Pres) > state.celula[i].pres)
            fluF = state.celula[i].acsr.ipr.FluidoPro;
        else
            fluF = state.celula[i].flui;
        readPhaseSourceLiquidQuality(state, source, fluF, i);
    } else if (state.celula[i].acsr.tipo == kAccessoryMultipleSource) {
        refreshPhaseSourceComposition(state, state.celula[i].acsr.injm.FluidoPro, state.celula[i].pres,
                                      state.celula[i].temp);
        if ((state.celula[i].acsr.injm.MassC + state.celula[i].acsr.injm.MassG +
             state.celula[i].acsr.injm.MassP) > 0.)
            fluF = state.celula[i].acsr.injm.FluidoPro;
        else
            fluF = state.celula[i].flui;
        readPhaseSourceLiquidQuality(state, source, fluF, i);
    } else if (state.celula[i].acsr.tipo == kAccessoryLeak && state.celula[i].acsr.fontechk.abertura > 1e-6) {
        refreshPhaseSourceComposition(state, state.celula[i].acsr.fontechk.fluidoP, state.celula[i].pres,
                                      state.celula[i].temp);
        refreshPhaseSourceComposition(state, state.celula[i].acsr.fontechk.fluidoPamb, state.celula[i].pres,
                                      state.celula[i].temp);
        if (state.celula[i].acsr.fontechk.presT > state.celula[i].acsr.fontechk.pamb) {
            fluF = state.celula[i].acsr.fontechk.fluidoP;
        } else {
            fluF = state.celula[i].acsr.fontechk.fluidoPamb;
        }
        readPhaseSourceLiquidQuality(state, source, fluF, i);
    } else if (state.celula[i].acsr.tipo == kAccessoryRadialPorous) {
        double tRes = state.celula[i].acsr.radialPoro.tRes;
        refreshPhaseSourceComposition(state, state.celula[i].acsr.radialPoro.flup, state.celula[i].pres, tRes);
        if ((state.celula[i].fontemassLR + state.celula[i].fontemassGR) > 1e-15)
            fluF = state.celula[i].acsr.radialPoro.flup;
        else
            fluF = state.celula[i].flui;
        readPhaseSourceLiquidQuality(state, source, fluF, i);
    } else if (state.celula[i].acsr.tipo == kAccessoryPorous2D) {
        double tRes = state.celula[i].acsr.poroso2D.dados.tRes;
        refreshPhaseSourceComposition(state, state.celula[i].acsr.poroso2D.dados.flup, state.celula[i].pres,
                                      tRes);
        if ((state.celula[i].fontemassLR + state.celula[i].fontemassGR) > 1e-15)
            fluF = state.celula[i].acsr.poroso2D.dados.flup;
        else
            fluF = state.celula[i].flui;
        readPhaseSourceLiquidQuality(state, source, fluF, i);
    } else if (state.celula[i].acsr.tipo == kAccessoryRecirculationUpstream ||
               state.celula[i].acsr.tipo == kAccessoryRecirculationDownstream) {
        const Cel &upstreamLeg = state.celula[state.celula[i].acsr.indMonRecic];
        const Cel &downstreamLeg = state.celula[state.celula[i].acsr.indJusRecic];
        if (downstreamLeg.pres > upstreamLeg.pres)
            fluF = downstreamLeg.flui;
        else
            fluF = upstreamLeg.flui;
        refreshPhaseSourceComposition(state, fluF, state.celula[i].pres, state.celula[i].temp);
        readPhaseSourceLiquidQuality(state, source, fluF, i);
    } else {
        fluF = state.celula[i].flui;
        source.tit = 0.;
    }
}

void upwindVapourAndMixtureFractions(const FluidTrackingState &state, PhaseFace &left, PhaseFace &right,
                                     int i, Vcr<double> &fracMol0, Vcr<double> &fracMol1,
                                     Vcr<double> &fracMol0G, Vcr<double> &fracMol1G, int ncomp) {
    if ((i > 0 || state.arq.ConContEntrada == 1) && (state.celula[i].MC - state.celula[i].Mliqini) >= 0.) {
        double pe;
        double te;
        if (i > 0) {
            pe = state.celula[i - 1].pres;
            te = state.celula[i - 1].temp;
        } else {
            pe = state.presE;
            te = state.tempE;
        }
        prepareVapourFaceComposition(left, (*state.celula[i].fluiL), pe, te,
                                     state.celula[i].alfL, fracMol0G, ncomp);
    } else {
        prepareVapourFaceComposition(left, state.celula[i].flui, state.celula[i].pres, state.celula[i].temp,
                                     state.celula[i].alf, fracMol0G, ncomp);
    }
    if ((state.celula[i + 1].MC - state.celula[i + 1].Mliqini) >= 0.) {
        prepareVapourFaceComposition(right, state.celula[i].flui, state.celula[i].pres, state.celula[i].temp,
                                     state.celula[i].alf, fracMol1G, ncomp);
    } else {
        prepareVapourFaceComposition(right, state.celula[i + 1].flui, state.celula[i + 1].pres,
                                     state.celula[i + 1].temp, state.celula[i + 1].alf, fracMol1G, ncomp);
    }

    if ((i > 0 || state.arq.ConContEntrada == 1) && (left.vazMasLiq + left.vazMasGas) >= 0) {
        copyMixtureFaceComposition(left, (*state.celula[i].fluiL), fracMol0, ncomp);
    } else {
        copyMixtureFaceComposition(left, state.celula[i].flui, fracMol0, ncomp);
    }
    if ((right.vazMasLiq + right.vazMasGas) >= 0) {
        copyMixtureFaceComposition(right, state.celula[i].flui, fracMol1, ncomp);
    } else {
        copyMixtureFaceComposition(right, state.celula[i + 1].flui, fracMol1, ncomp);
    }
}

void upwindLiquidFractions(const FluidTrackingState &state, PhaseFace &left, PhaseFace &right, int i,
                           Vcr<double> &fracMol0O, Vcr<double> &fracMol1O, int ncomp) {
    if ((i > 0 || state.arq.ConContEntrada == 1) && state.celula[i].Mliqini >= 0.) {
        double pe;
        double te;
        if (i > 0) {
            pe = state.celula[i - 1].pres;
            te = state.celula[i - 1].temp;
        } else {
            pe = state.presE;
            te = state.tempE;
        }
        prepareLiquidFaceTransport(left, (*state.celula[i].fluiL), state.celula[i].fluicol, pe,
                                   te, state.celula[i].QL, state.celula[i].alfL, fracMol0O,
                                   ncomp);
    } else {
        prepareLiquidFaceTransport(left, state.celula[i].flui, state.celula[i].fluicol, state.celula[i].pres,
                                   state.celula[i].temp, state.celula[i].QL, state.celula[i].alf, fracMol0O,
                                   ncomp);
    }
    if (state.celula[i + 1].Mliqini >= 0.) {
        prepareLiquidFaceTransport(right, state.celula[i].flui, state.celula[i].fluicol, state.celula[i].pres,
                                   state.celula[i].temp, state.celula[i].QL, state.celula[i].alf, fracMol1O,
                                   ncomp);
    } else {
        prepareLiquidFaceTransport(right, state.celula[i + 1].flui, state.celula[i].fluicol,
                                   state.celula[i + 1].pres, state.celula[i + 1].temp, state.celula[i + 1].QL,
                                   state.celula[i + 1].alf, fracMol1O, ncomp);
    }
}

void upwindLeftFacePhaseLiquidProperties(const FluidTrackingState &state, PhaseFace &left, int i,
                                         double tH, double tL) {
    if ((i > 0 || state.arq.ConContEntrada == 1) && state.celula[i].QL >= 0.) {
        double upstreamPressure;
        double upstreamTemperature;
        if (i > 0) {
            upstreamPressure = state.celula[i - 1].pres;
            upstreamTemperature = state.celula[i - 1].temp;
        } else {
            upstreamPressure = state.presE;
            upstreamTemperature = state.tempE;
        }
        if (state.arq.ConContEntrada == 0)
            left.betI = state.celula[i - 1].betPigD;
        else
            left.betI = state.betaE;
        preparePhaseLiquidFace(left, (*state.celula[i].fluiL), upstreamPressure, upstreamTemperature,
                               tH, tL);
    } else {
        left.betI = state.celula[i].betPigE;
        preparePhaseLiquidFace(left, state.celula[i].flui, state.celula[i].pres, state.celula[i].temp,
                               tH, tL);
    }
}

void transportCellPhaseMolarFractions(const FluidTrackingState &state, int i, Vcr<double> &BSW,
                                      Vcr<double> &denag, Vcr<double> &VISCL, Vcr<double> &VISCH,
                                      Vcr<double> &fracMol0, Vcr<double> &fracMol1, Vcr<double> &fracMol0O,
                                      Vcr<double> &fracMol1O, Vcr<double> &fracMol0G, Vcr<double> &fracMol1G,
                                      double temperatureHigh, double tL, double dt, ProFlu *fluC,
                                      int ncomp) {

    PhaseFace left;
    PhaseFace right;
    PhaseSource source;
    PhaseCell cell;
    double at = state.celula[i].duto.area;
    double dx = state.celula[i].dx;
    ProFlu fluF;

    preparePhaseFacesAndCellWeight(state, left, right, cell, i, temperatureHigh, tL, ncomp);

    upwindLiquidFractions(state, left, right, i, fracMol0O, fracMol1O, ncomp);

    upwindVapourAndMixtureFractions(state, left, right, i, fracMol0, fracMol1, fracMol0G, fracMol1G, ncomp);

    preparePhaseMixtureSource(state, source, fluF, i, ncomp);
    fluC[i] = state.celula[i].flui;
    int limCorrige = 1;
    if (state.kontaRenovaComp == state.arq.miniTabAtraso || state.arq.miniTabAtraso == 0)
        limCorrige = 2;
    solveCellPhaseMolarFractions(state, left, right, cell, source, limCorrige, fluF, i, fracMol0, fracMol1,
                                 dt, fluC, ncomp);
    updatePhaseMoleInventory(state, cell, fluC, i);
    transportPhaseLiquidProperties(state, left, right, cell, source, fluF, i, BSW, denag, VISCL, VISCH,
                                   temperatureHigh, tL, dx, at, dt);
}

} // namespace

void transportPhaseMolarFractions(const FluidTrackingState &state, ProFlu fluiRev) {
    Vcr<double> BSW(state.ncel);
    Vcr<double> denag(state.ncel);
    Vcr<double> VISCL(state.ncel);
    Vcr<double> VISCH(state.ncel);
    int ncomp = state.arq.npseudo;
    ProFlu *fluC;
    fluC = new ProFlu[state.ncel];
    Vcr<double> fracMol0(ncomp);
    Vcr<double> fracMol1(ncomp);
    Vcr<double> fracMol0O(ncomp);
    Vcr<double> fracMol1O(ncomp);
    Vcr<double> fracMol0G(ncomp);
    Vcr<double> fracMol1G(ncomp);
    Vcr<double> fracMolF(ncomp);
    if (state.celula[0].acsr.tipo == kAccessoryRadialPorous &&
        (state.celula[0].fontemassCR + state.celula[0].fontemassGR + state.celula[0].fontemassLR) > 0.)
        state.celula[0].flui.BSW = state.celula[0].acsr.radialPoro.BSW;
    else if (state.celula[0].acsr.tipo == kAccessoryPorous2D &&
             (state.celula[0].fontemassCR + state.celula[0].fontemassGR + state.celula[0].fontemassLR) > 0.)
        state.celula[0].flui.BSW = state.celula[0].acsr.poroso2D.dados.transfer.BSW;
    double dt = state.celula[1].dt;
    double tL = 0.;
    double temperatureHigh = 70.;
    if (state.kontaRenovaComp == state.arq.miniTabAtraso && state.arq.miniTabAtraso > 0)
        (*state.vg1dSP).modoTransiente = 0;
    int imin = 1;
    if ((*state.vg1dSP).chaverede != 0 &&
        (state.celula[0].acsr.tipo == kAccessoryMultipleSource || state.arq.ConContEntrada > 0))
        imin = 0;

    for (int i = imin; i < state.ncel; i++) {
        transportCellPhaseMolarFractions(state, i, BSW, denag, VISCL, VISCH, fracMol0, fracMol1, fracMol0O,
                                         fracMol1O, fracMol0G, fracMol1G, temperatureHigh, tL, dt,
                                         fluC, ncomp);
    }
    for (int i = imin; i <= state.ncel - 1; i++) {
        publishPhaseCellProperties(state, fluC, i, BSW, denag, VISCL, VISCH, temperatureHigh, tL);
    }

    updatePhaseOutletProperties(state, fluiRev, BSW, denag, VISCL, VISCH, temperatureHigh, tL);
    delete[] fluC;
    if (state.arq.miniTabAtraso > 0)
        (*state.vg1dSP).modoTransiente = 1;
}

void correctGasSpecificGravity(Cel *const &celula, const Ler &input, const int &iterperm, int i) {
    if (input.corrDeng == 0) { // this switch, for black oil, distinguishes
        // between the density of dissolved gas and of free gas
        // rDgD = ratio between the density of the dissolved gas and the gas at standard conditions
        // rDgL = ratio between the density of the free gas and the gas at standard conditions
        // arq.corrDeng==0 means no distinction between the densities
        celula[i].flui.rDgD = 1.;
        celula[i].flui.rDgL = 1.;
        celula[i].flui.PCis = celula[i].flui.PC;
        celula[i].flui.TCis = celula[i].flui.TC;
        if (celula[i].acsr.tipo == kAccessoryGasInjection && celula[i].acsr.injg.seco == 0) {
            celula[i].acsr.injg.FluidoPro.rDgD = 1.;
            celula[i].acsr.injg.FluidoPro.rDgL = 1.;
        }
        if (celula[i].acsr.tipo == kAccessoryLiquidInjection) {
            celula[i].acsr.injl.FluidoPro.rDgD = 1.;
            celula[i].acsr.injl.FluidoPro.rDgL = 1.;
        } else if (celula[i].acsr.tipo == kAccessoryInflowPerformance) {
            celula[i].acsr.ipr.FluidoPro.rDgD = 1.;
            celula[i].acsr.ipr.FluidoPro.rDgL = 1.;
        } else if (celula[i].acsr.tipo == kAccessoryMultipleSource) {
            celula[i].acsr.injm.FluidoPro.rDgD = 1.;
            celula[i].acsr.injm.FluidoPro.rDgL = 1.;
        }
        if (celula[i].acsr.tipo == kAccessoryRadialPorous) {
            celula[i].acsr.radialPoro.flup.rDgD = 1.;
            celula[i].acsr.radialPoro.flup.rDgL = 1.;
            for (int iRP = 0; iRP < celula[i].acsr.radialPoro.ncel; iRP++) {
                celula[i].acsr.radialPoro.celula[iRP].flup.rDgD = 1.;
                celula[i].acsr.radialPoro.celula[iRP].flup.rDgL = 1.;
            }
        }
        if (celula[i].acsr.tipo == kAccessoryPorous2D) {
            celula[i].acsr.poroso2D.dados.flup.rDgD = 1.;
            celula[i].acsr.poroso2D.dados.flup.rDgL = 1.;
            for (int iRP = 0; iRP < celula[i].acsr.poroso2D.dados.transfer.ncel; iRP++) {
                celula[i].acsr.poroso2D.dados.transfer.celula[iRP].flup.rDgD = 1.;
                celula[i].acsr.poroso2D.dados.transfer.celula[iRP].flup.rDgL = 1.;
            }
            for (int iRP = 0; iRP < celula[i].acsr.poroso2D.malha.nele; iRP++) {
                celula[i].acsr.poroso2D.malha.mlh2d[iRP].flup.rDgD = 1.;
                celula[i].acsr.poroso2D.malha.mlh2d[iRP].flup.rDgL = 1.;
            }
        }
    } else { // case arq.corrDeng==1, which means the densities are distinguished
        int k = i - 1;
        if (iterperm != 0)
            k = i;
        celula[i].flui.razDegD(celula[k].pres, celula[k].temp);
        celula[i].flui.rzDegL(celula[k].pres, celula[k].temp);
        celula[i].flui.PcTcIS(); // as the free-gas density changed, its critical
        // pressures must be recomputed
        // if there is a source, computes the sources' in-situ densities
        if (celula[i].acsr.tipo == kAccessoryGasInjection && celula[i].acsr.injg.seco == 0) { // liquid source
            celula[i].acsr.injg.FluidoPro.razDegD(celula[k].pres, celula[k].temp);
            celula[i].acsr.injg.FluidoPro.rzDegL(celula[k].pres, celula[k].temp);
        }
        if (celula[i].acsr.tipo == kAccessoryLiquidInjection) { // liquid source
            celula[i].acsr.injl.FluidoPro.razDegD(celula[k].pres, celula[k].temp);
            celula[i].acsr.injl.FluidoPro.rzDegL(celula[k].pres, celula[k].temp);
        } else if (celula[i].acsr.tipo == kAccessoryInflowPerformance) { // ipr
            celula[i].acsr.ipr.FluidoPro.razDegD(celula[k].pres, celula[k].temp);
            celula[i].acsr.ipr.FluidoPro.rzDegL(celula[k].pres, celula[k].temp);
        } else if (celula[i].acsr.tipo == kAccessoryMultipleSource) { // generic mass source
            celula[i].acsr.injm.FluidoPro.razDegD(celula[k].pres, celula[k].temp);
            celula[i].acsr.injm.FluidoPro.rzDegL(celula[k].pres, celula[k].temp);
        }
        if (celula[i].acsr.tipo == kAccessoryRadialPorous) {
            celula[i].acsr.radialPoro.flup.razDegD(celula[i].pres, celula[i].temp);
            celula[i].acsr.radialPoro.flup.rzDegL(celula[i].pres, celula[i].temp);
            for (int iRP = 0; iRP < celula[i].acsr.radialPoro.ncel; iRP++) {
                double pres = celula[i].acsr.radialPoro.celula[iRP].Pcamada;
                double temp = celula[i].acsr.radialPoro.tRes;
                celula[i].acsr.radialPoro.celula[iRP].flup.razDegD(pres, temp);
                celula[i].acsr.radialPoro.celula[iRP].flup.rzDegL(pres, temp);
            }
        }
        if (celula[i].acsr.tipo == kAccessoryPorous2D) {
            celula[i].acsr.poroso2D.dados.flup.razDegD(celula[i].pres, celula[i].temp);
            celula[i].acsr.poroso2D.dados.flup.rzDegL(celula[i].pres, celula[i].temp);
            for (int iRP = 0; iRP < celula[i].acsr.poroso2D.dados.transfer.ncel; iRP++) {
                double pres = celula[i].acsr.poroso2D.dados.transfer.celula[iRP].Pcamada;
                double temp = celula[i].acsr.poroso2D.dados.transfer.tRes;
                celula[i].acsr.poroso2D.dados.transfer.celula[iRP].flup.razDegD(pres, temp);
                celula[i].acsr.poroso2D.dados.transfer.celula[iRP].flup.rzDegL(pres, temp);
            }
            for (int iRP = 0; iRP < celula[i].acsr.poroso2D.malha.nele; iRP++) {
                double pres = celula[i].acsr.poroso2D.malha.mlh2d[iRP].cel2D.presC;
                double temp = celula[i].acsr.poroso2D.malha.mlh2d[iRP].tRes;
                celula[i].acsr.poroso2D.malha.mlh2d[iRP].flup.razDegD(pres, temp);
                celula[i].acsr.poroso2D.malha.mlh2d[iRP].flup.rzDegL(pres, temp);
            }
        }
    }
}

} // namespace sisprod::fluidtracking
