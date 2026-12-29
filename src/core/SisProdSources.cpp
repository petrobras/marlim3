#include "SisProdSources.h"
#include "SisProdSourcesInternal.h"

#include "Leitura.h"
#include "SisProdConstants.h"
#include "celula3.h"
#include "SimulationContext.h"
#include "UnitConversions.h"

#include <algorithm>
#include <iostream>
#include <math.h>

namespace sisprod::sources {

using enum sisprod::AccessoryKind;
using sisprod::kAirDensityAtStandardConditions;
using sisprod::kGravity;

namespace {

void consumeHydrateFormationMass(const SourceState &state, double &gas_consumido_Mg, double &agua_consumida_Mw, int ind) {
    const bool hydrateModel2Active = state.arq.calculaEnvelope == 1 && state.arq.tipoHmodel == 2 && (*state.vg1dSP).lixo5 > 0.01;
    const bool hydrateModel3Active = state.arq.calculaEnvelope == 1 && state.arq.tipoHmodel == 3 && (*state.vg1dSP).lixo5 > 0.01;
    if (hydrateModel2Active || hydrateModel3Active) {

        agua_consumida_Mw = state.celula[ind].agua_consumida_massa_step;

        gas_consumido_Mg = state.celula[ind].gas_consumido_massa_step;

        // Update the BSW
        double crossSectionArea = state.celula[ind].duto.area;
        double cellLength = state.celula[ind].dx;
        double Vlivre = std::max(crossSectionArea * cellLength -
                                              (hydrateModel2Active ? state.celula[ind].V_h : state.celula[ind].V_h_total), 1e-12);

        double frac_agua = std::max((1-state.celula[ind].alfR)*(1-state.celula[ind].betR)*state.celula[ind].FW, 1e-12);
        double frac_oleo = std::max((1-state.celula[ind].alfR)*(1-state.celula[ind].betR)*(1-state.celula[ind].FW), 1e-12);

        double Vagua = frac_agua * Vlivre;
        double Voil = frac_oleo * Vlivre;

        double rho_w = std::max(state.celula[ind].flui.MasEspAgua(state.celula[ind].pres, state.celula[ind].temp), 1e-12);
        double Vagua_new = Vagua - agua_consumida_Mw / rho_w;
        if (Vagua_new < 0.0) Vagua_new = 0.0;

        const double previousWaterCut = state.celula[ind].flui.BSW;
        double den = Voil + Vagua_new;
        if (den > 1e-12) {
            state.celula[ind].flui.BSW = Vagua_new / den;
        }
        if (hydrateModel2Active && ind == 3)
            std::cout << " t [s]: " << (*state.vg1dSP).lixo5 << " BSW: " << previousWaterCut
                      << " FW: " << state.celula[ind].FW << " frac_agua: " << frac_agua
                      << " BSW atualizada apos acoplamento " << state.celula[ind].flui.BSW << std::endl;

    }
}

double inSituWaterFraction(const Cel &receivingCell, Cel &donorCell) {
    double bo;
    double ba;
    if (receivingCell.flui.RGO < 1e7) {
        double solutionGasOilRatio = donorCell.flui.RS(receivingCell.pres, receivingCell.temp);
        bo = donorCell.flui.BOFunc(receivingCell.pres, receivingCell.temp, solutionGasOilRatio);
        ba = donorCell.flui.BAFunc(receivingCell.pres, receivingCell.temp);
    } else {
        bo = 1;
        ba = 0.;
    }
    return donorCell.flui.BSW * ba /
           (bo + ba * donorCell.flui.BSW - donorCell.flui.BSW * bo);
}

/// Gas mass fraction of a mixture whose free gas is in equilibrium with the produced
/// fluid: the produced fluid's free-gas mass fraction, weighted by the produced share
/// of the liquid mass. A liquid of complementary fluid alone takes the in-situ fraction.
template <typename FreeGasMassFraction, typename GasDensity>
double equilibriumGasMassFraction(double alf, double bet, double producedDensity,
                                  double complementaryDensity,
                                  FreeGasMassFraction freeGasMassFraction,
                                  GasDensity gasDensity) {
    if (alf > 1. - 1e-9)
        return 1.;
    if (alf < 1e-9)
        return 0.;
    double rholmix = (1 - bet) * producedDensity + bet * complementaryDensity;
    double titBeta = (1 - bet) * producedDensity / rholmix;
    double titH = freeGasMassFraction();
    if (titBeta > 1e-9)
        return titH / (titH + (1. - titH) / titBeta);
    double tit = alf * gasDensity();
    return tit / (tit + (1 - alf) * complementaryDensity);
}

/// Water cut of the reservoir fluid reaching the well, from the water and oil flow
/// rates of radial cell 2 of the porous medium.
double radialPorousProducedWaterCut(const Cel &cell) {
    const auto &radialCell = cell.acsr.radialPoro.celula[2];
    double pres = cell.pres;
    double temp = cell.temp;
    double fw = radialCell.flup.FracAguaInSitu(pres, temp);
    double FG = radialCell.alf;
    double ba = radialCell.flup.BAFunc(pres, temp);
    double bo = radialCell.flup.BOFunc(pres, temp);

    double qal = radialCell.QwcamadaR;
    double qaa = radialCell.QfcamadaR * (1. - FG) * fw;
    double qov = radialCell.QfcamadaR * (1. - FG) * (1. - fw);

    double qom = fabs(qov / bo);
    double qat = fabs(qal + qaa) / ba;

    if (qom + qat > 1e-5)
        return qat / (qom + qat);
    return 1.;
}

/// Free-water fraction of the flow going from the well into the radial porous medium.
double radialPorousFreeWaterFraction(const Cel &cell) {
    double qgas = 0.;
    if (cell.QG < 0)
        qgas = fabs(cell.QG);
    double qliq = 0.;
    double qad = 0.;
    if (cell.QL < 0) {
        qliq = fabs(cell.QL);
        const double reservoirWaterCut = cell.acsr.radialPoro.celula[0].flup.BSW;
        if (cell.bet < 1. - 1e-5 && cell.flui.BSW > reservoirWaterCut) {
            double pres = cell.pres;
            double temp = cell.temp;
            double ba = cell.flui.BAFunc(pres, temp);
            double bo = cell.flui.BOFunc(pres, temp);
            double delBSW = ba * (cell.flui.BSW - reservoirWaterCut);
            qad = ((1. - cell.bet) / (bo + cell.flui.BSW * ba / (1. - cell.flui.BSW))) *
                  (delBSW / (1. - cell.flui.BSW)) * qliq;
        }
    }
    double fracagualivre = 0.;
    if ((qliq + qgas) > 1e-5)
        fracagualivre = (cell.bet * qliq + qad) / (qliq + qgas);
    return fracagualivre;
}

/// Produced share of the liquid mass (titBeta) and free-gas mass fraction of the
/// produced fluid (titH) in an inflow-performance cell, at its pressure scaled by
/// 1 + pressureIncrement.
void inflowPerformancePhaseShares(const SourceState &state, int ind, double pressureIncrement,
                                  double &titBeta, double &titH) {
    const Cel &cell = state.celula[ind];
    const Cel &nextCell = state.celula[ind + 1];
    double pr = cell.pres * (1. + pressureIncrement);
    double tr = cell.temp;
    double rholp = nextCell.flui.MasEspLiq(pr, tr);
    double rholc = nextCell.fluicol.MasEspFlu(pr, tr);
    double rholmix = (1 - cell.bet) * rholp + cell.bet * rholc;
    titBeta = (1 - cell.bet) * rholp / rholmix;
    titH = cell.flui.FracMassHidra(pr, tr);
}

void refreshLeakSource(const SourceState &state, int ind) {
    Cel &cell = state.celula[ind];
    auto &source = cell.acsr.fontechk;
    source.fluidoP = cell.flui;
    source.presT = cell.pres;
    source.tempT = cell.temp;
    double pres = cell.pres;
    double cellTemperature = cell.temp;
    double alf = cell.alf;
    double betM = cell.bet;
    double rhog = cell.flui.MasEspGas(pres, cellTemperature);
    double producedLiquidDensity = cell.flui.MasEspLiq(pres, cellTemperature);
    double complementaryLiquidDensity = cell.fluicol.MasEspFlu(pres, cellTemperature);
    if (source.modoTitulo == 0)
        source.titT = alf * rhog /
                      (alf * rhog + (1 - alf) *
                       (betM * complementaryLiquidDensity + (1 - betM) * producedLiquidDensity));
    else
        source.titT = equilibriumGasMassFraction(
            alf, betM, producedLiquidDensity, complementaryLiquidDensity,
            [&] { return source.fluidoP.FracMassHidra(pres, cellTemperature); },
            [&] { return cell.flui.MasEspGas(pres, cellTemperature); });
    source.betIST = betM;
    int iconex = -1;
    if (!((*state.vg1dSP).chaveRedeParalela == 0 || (*state.vg1dSP).iterRede > 0 || state.redeParalelaS == 1 || state.redeParalelaCCsecundario == 1)) {
        int nfonte = state.indFonteRedeParalelaIni.size();
        for (int ifonte = 0; ifonte < nfonte; ifonte++) {
            if (state.indFonteRedeParalelaIni[ifonte] == ind) {
                iconex = ifonte;
                break;
            }
        }
    }
    if (iconex < 0) {
        source.VMas();
        cell.fontemassLR += source.masP;
        cell.fontemassCR += source.masC;
        cell.fontemassGR += source.masG;
    } else {
        cell.fontemassLR += state.parallelSourceProductionLiquid[iconex];
        cell.fontemassCR += state.parallelSourceComplementaryLiquid[iconex];
        cell.fontemassGR += state.fonteMgRedeParalelaIni[iconex];
    }
}

void advanceRadialPorousSource(const SourceState &state, int cellIndex) {
    Cel &cell = state.celula[cellIndex];
    auto &source = cell.acsr.radialPoro;
    source.Pint = cell.pres;
    source.sWPoc = source.AguaLivreFracPoc[0] = radialPorousFreeWaterFraction(cell);
    source.pW.val[0] = cell.pres;
    if (state.modoPerm == 0 && (*state.vg1dSP).lixo5 > 1e-15) {
        if (source.celula[1].Pcamada < source.celula[2].Pcamada || source.tipoModelOleo == 2) {
            source.celula[0].ip = source.ip;
            source.avancoPressao();
            cell.fontemassLR = source.fluxIni + source.fluxIniA;
            cell.fontemassCR = 0.;
            cell.fontemassGR = source.fluxIniG;
        } else {
            // Injection into the reservoir: the well fluid enters split by the free-gas
            // mass fraction of the produced fluid at the cell conditions.
            source.celula[0].ip = 0 * source.ipInj;
            source.avancoPressao();
            double vmassT = source.fluxIni + source.fluxIniA + source.fluxIniG;
            double deriTot = source.DfluxIni + source.DfluxIniG + source.DfluxIniA;
            double titH = cell.flui.FracMassHidra(cell.pres, cell.temp);

            cell.fontemassLR += (1. - titH) * vmassT;
            cell.fontemassCR += 0.;
            cell.fontemassGR += titH * vmassT;

            source.DfluxIni = (1. - titH) * deriTot;
            source.DfluxIniA = 0.;
            source.DfluxIniG = titH * deriTot;
        }
    } else {
        source.pseudoTrans(1);
        cell.fontemassLR = source.fluxIni + source.fluxIniA;
        cell.fontemassCR = 0.;
        cell.fontemassGR = source.fluxIniG;
    }
    source.flup.BSW = radialPorousProducedWaterCut(cell);
}

void advancePorous2DSource(const SourceState &state, int ind) {
    Cel &cell = state.celula[ind];
    auto &source = cell.acsr.poroso2D;
    source.dados.pW.val[0] = cell.pres;
    // Use the next array cell's fluid at this cell's pressure and temperature.
    double vfw = inSituWaterFraction(cell, state.celula[ind + 1]);
    source.sWPoc = vfw * (1. - source.dados.satAconat) + source.dados.satAconat;
    source.dados.transfer.sWPoc = source.sWPoc;
    source.dados.pInt = cell.pres;
    source.dados.transfer.Pint = cell.pres;
    if (state.modoPerm == 0)
        source.avancoPressao();
    else
        source.pseudoTransientePoroso();
    cell.fontemassLR = source.dados.transfer.fluxIni + source.dados.transfer.fluxIniA;
    cell.fontemassCR = 0.;
    cell.fontemassGR = source.dados.transfer.fluxIniG;
}

void refreshChokeMultipleAndPorousSources(const SourceState &state, int ind) {
    if (state.celula[ind].acsr.tipo == kAccessoryLeak) {
        refreshLeakSource(state, ind);
    }
    if (state.celula[ind].acsr.tipo == kAccessoryMultipleSource) {
        Cel &cell = state.celula[ind];
        if (cell.acsr.injm.condTermo == 1) {
            cell.fontemassLR = cell.acsr.injm.MassP;
            cell.fontemassCR = cell.acsr.injm.MassC;
            cell.fontemassGR = cell.acsr.injm.MassG;
        } else {
            cell.fontemassCR = cell.acsr.injm.MassC;
            double masT = cell.acsr.injm.MassP + cell.acsr.injm.MassG;
            double tit = cell.acsr.injm.FluidoPro.FracMassHidra(cell.pres, cell.temp);
            cell.acsr.injm.MassG = cell.fontemassGR = masT * tit;
            cell.acsr.injm.MassP = cell.fontemassLR = masT - cell.fontemassGR;
        }
    }
    if (state.celula[ind].acsr.tipo == kAccessoryRadialPorous) {
        advanceRadialPorousSource(state, ind);
    }
    if (state.celula[ind].acsr.tipo == kAccessoryPorous2D) {
        advancePorous2DSource(state, ind);
    }
}

void applyGasInjectionSource(const SourceState &state, int ind, double cellPressure, double tr) {
    Cel &cell = state.celula[ind];
    auto &source = cell.acsr.injg;
    if (source.tipoflu == 0) {
        double masgas = source.VMas(cellPressure, tr);
        if (fabs(masgas) < (*state.vg1dSP).localtiny)
            masgas = 0.;
        if (source.seco == 1) {
            cell.fontemassGR += masgas;
            cell.fontemassLR = 0.;
            cell.fontemassCR = 0.;
        } else {
            double tit;
            if (state.arq.flashCompleto != 2)
                tit = source.FluidoPro.FracMassHidra(1., 20.);
            else
                tit = source.FluidoPro.dStockTankVaporMassFraction;
            double masT = masgas / tit;
            tit = source.FluidoPro.FracMassHidra(cellPressure, tr);
            cell.fontemassGR += masT * tit;
            cell.fontemassLR += masT * (1. - tit);
            double rcomp = source.fluidocol.MasEspFlu(1., 20.);
            cell.fontemassCR += rcomp * source.razCompGas * source.QGas / units::kSecondsPerDay;
        }
    } else {
        cell.fontemassGR += 0.;
        cell.fontemassLR = 0.;
        cell.fontemassCR = source.QGas;
    }
}

void applyLiquidInjectionSource(const SourceState &state, int cellIndex, double cellPressure, double cellTemperature) {
    Cel &cell = state.celula[cellIndex];
    auto &source = cell.acsr.injl;
    double complementaryFluidStandardDensity = source.fluidocol.MasEspFlu(1.001, 15.);
    cell.fontemassCR += complementaryFluidStandardDensity * source.QLiq * source.bet / units::kSecondsPerDay;
    double massic = source.QLiq * (1. - source.bet) / units::kSecondsPerDay;
    double Rhogs = source.FluidoPro.Deng * kAirDensityAtStandardConditions;
    double standardProducedLiquidDensity = (1000 * 141.5 / (131.5 + source.FluidoPro.API)) * (1 - source.FluidoPro.BSW) + 1000. * source.FluidoPro.Denag * source.FluidoPro.BSW;
    double multiplicador = (standardProducedLiquidDensity + source.FluidoPro.RGO * Rhogs * (1 - source.FluidoPro.BSW));
    double productionFluidMassFlowRate = massic * multiplicador;
    double gasMassFraction = source.FluidoPro.FracMassHidra(cellPressure, cellTemperature);
    cell.fontemassLR += (1. - gasMassFraction) * productionFluidMassFlowRate;
    cell.fontemassGR += gasMassFraction * productionFluidMassFlowRate;
}

/// Flow from the well into the reservoir, split by the free-gas mass fraction of the
/// produced fluid, with its pressure derivatives taken by a forward difference.
void applyEquilibriumReservoirInjection(const SourceState &state, int ind, double pr, double tr) {
    Cel &cell = state.celula[ind];
    auto &source = cell.acsr.ipr;
    double titBeta;
    double titH;
    double titBeta2;
    double titH2;
    double deri = 0.001;
    inflowPerformancePhaseShares(state, ind, 0., titBeta, titH);
    inflowPerformancePhaseShares(state, ind, deri, titBeta2, titH2);
    double Rhogs = cell.flui.Deng * kAirDensityAtStandardConditions;
    double rhocs = cell.fluicol.MasEspFlu(1., 20.);
    // Mass per standard volume of the mixture the inflow curve moves.
    const auto mixtureMassPerStandardVolume = [&](double pressure) {
        double rholc = cell.fluicol.MasEspFlu(pressure, tr);
        double bo = cell.flui.BOFunc(pressure, tr);
        double ba = cell.flui.BAFunc(pressure, tr);
        double bc = rhocs / rholc;
        double xa = cell.flui.FracAguaInSitu(pressure, tr);
        double fo = (1. - xa) * (1. - cell.bet) / bo;
        double fa = xa * (1. - cell.bet) / ba;
        double fc = cell.bet / bc;
        double ft = fo + fa + fc;
        double multiplica = ((1000 * 141.5 / (131.5 + cell.flui.API)) * fo / ft +
                             1000. * cell.flui.Denag * fa / ft +
                             cell.flui.RGO * Rhogs * fo / ft + rhocs * fc / ft);
        if (cell.alf > 1. - 1e-9)
            multiplica = Rhogs;
        if (cell.bet > 1. - 1e-9 && cell.alf > 1e-9) {
            double rhog = cell.flui.MasEspGas(pressure, tr);
            multiplica = cell.alf * rhog / (1 - cell.alf) + rhocs;
        }
        return multiplica;
    };
    double multiplica = mixtureMassPerStandardVolume(pr);
    double multiplica2 = mixtureMassPerStandardVolume(pr * (1. + deri));

    double vmassT = multiplica * source.VMas(pr, tr);
    double vmassT2 = multiplica2 * source.VMas(pr * (1. + deri), tr);
    cell.fontemassLR += titBeta * (1. - titH) * vmassT;
    cell.fontemassCR += (1. - titBeta) * vmassT;
    cell.fontemassGR += titBeta * titH * vmassT;
    source.deriP = (titBeta2 * (1. - titH2) * vmassT2 - titBeta * (1. - titH) * vmassT) / (deri * pr);
    source.deriC = ((1. - titBeta2) * vmassT2 - (1. - titBeta2) * (1. - titH) * vmassT) / (deri * pr);
    source.deriG = (titBeta2 * titH2 * vmassT2 - titBeta * titH * vmassT) / (deri * pr);
}

/// Flow from the well into the reservoir with the in-situ phase fractions of the cell,
/// with its pressure derivatives taken by a forward difference.
void applyInSituReservoirInjection(const SourceState &state, int ind, double pr, double tr) {
    Cel &cell = state.celula[ind];
    auto &source = cell.acsr.ipr;
    double deri = 0.001;
    double vmassT = source.VMas(pr, tr);
    double vmassT2 = source.VMas(pr * (1. + deri), tr);
    double rhol = cell.flui.MasEspLiq(pr, tr);
    double rhoc = cell.fluicol.MasEspFlu(pr, tr);
    double rhog = cell.flui.MasEspGas(pr, tr);
    double rhol2 = cell.flui.MasEspLiq(pr * (1. + deri), tr);
    double rhoc2 = cell.fluicol.MasEspFlu(pr * (1. + deri), tr);
    double rhog2 = cell.flui.MasEspGas(pr * (1. + deri), tr);
    double rhocs = cell.fluicol.MasEspFlu(1., 20.);
    double Rhogs = cell.flui.Deng * kAirDensityAtStandardConditions;

    double bo = cell.flui.BOFunc(pr, tr);
    double ba = cell.flui.BAFunc(pr, tr);
    double bc = rhocs / rhoc;
    double bg = Rhogs / rhog;
    double xa = cell.flui.FracAguaInSitu(pr, tr);

    double bo2 = cell.flui.BOFunc(pr * (1. + deri), tr);
    double ba2 = cell.flui.BAFunc(pr * (1. + deri), tr);
    double bc2 = rhocs / rhoc2;
    double bg2 = Rhogs / rhog2;

    if (cell.alf < 1. - 1e-5 && xa < 1. - 1e-5 && cell.bet < 1 - 1e-5) {
        vmassT *= (bo / ((1. - cell.alf) * (1. - xa) * (1. - cell.bet)));
        vmassT2 *= (bo2 / ((1. - cell.alf) * (1. - cell.bet)));
    } else if (cell.alf < 1. - 1e-5 && cell.bet < 1 - 1e-5) {
        vmassT *= (ba / ((1. - cell.alf) * (1. - cell.bet)));
        vmassT2 *= (ba2 / ((1. - cell.alf) * (1. - cell.bet)));
    } else if (cell.alf < 1. - 1e-5) {
        vmassT *= (bc / ((1. - cell.alf)));
        vmassT2 *= (bc2 / ((1. - cell.alf)));
    } else {
        vmassT *= (bg / ((1. - cell.alf)));
        vmassT2 *= (bg2 / ((1. - cell.alf)));
    }

    cell.fontemassLR += (1. - cell.alf) * (1. - cell.bet) * vmassT * rhol;
    cell.fontemassCR += (1. - cell.alf) * cell.bet * vmassT * rhoc;
    cell.fontemassGR += 1 * cell.alf * vmassT * rhog;

    source.deriP = ((1. - cell.alf) * (1. - cell.bet) * rhol2 * vmassT2 - cell.fontemassLR) / (deri * pr);
    source.deriC = ((1. - cell.alf) * cell.bet * rhoc2 * vmassT2 - cell.fontemassCR) / (deri * pr);
    source.deriG = (cell.alf * rhog2 * vmassT2 - cell.fontemassGR) / (deri * pr);
}

void applyInflowPerformanceSource(const SourceState &state, int ind, double pr, double tr) {
    Cel &cell = state.celula[ind];
    auto &source = cell.acsr.ipr;
    // Without an inflow control valve, or with one at least half open, the inflow
    // curve applies at the cell pressure.
    const bool usesInflowCurve = source.ICV == 0 ||
                                 source.chokeICV.AreaGarg >= (1e-3 + 0.5) * source.chokeICV.AreaTub;
    if (!usesInflowCurve) {
        double annulusPressure = -1.;
        if (state.vg1dSP->lixo5 > 0.)
            annulusPressure = source.presAnul;
        source.VMasICV(pr, tr, cell.alf, cell.bet,
                       cell.flui, cell.fontemassGR, cell.fontemassLR, annulusPressure);
        return;
    }
    if (source.ICV == 1)
        source.presAnul = pr;
    if (pr < source.Pres) {
        cell.fontemassLR += source.MasL(pr, tr);
        cell.fontemassCR = 0.;
        cell.fontemassGR += source.MasG(pr, tr);
    } else if (source.modoTituloInj == 1) {
        applyEquilibriumReservoirInjection(state, ind, pr, tr);
    } else {
        applyInSituReservoirInjection(state, ind, pr, tr);
    }
}

void refreshRecirculationFlow(const SourceState &state, int ind) {
    Cel &cell = state.celula[ind];
    Cel &downstream = state.celula[cell.acsr.indJusRecic];
    auto &source = downstream.acsr.fontechk;
    source.fluidoP = downstream.flui;
    source.presT = downstream.pres;
    source.tempT = downstream.temp;
    double pres = downstream.pres;
    double temp = downstream.temp;
    double alf = downstream.alf;
    double bet = downstream.bet;
    double rhog = downstream.flui.MasEspGas(pres, temp);
    double producedDensity = downstream.flui.MasEspLiq(pres, temp);
    double rhoC = downstream.fluicol.MasEspFlu(pres, temp);
    source.pamb = cell.pres;
    source.tamb = cell.temp;
    source.fluidoPamb = cell.flui;
    if (source.modoTitulo == 0)
        source.titT = alf * rhog /
                      (alf * rhog + (1 - alf) *
                       (bet * rhoC + (1 - bet) * producedDensity));
    else if (source.modoTitulo == 1)
        source.titT = equilibriumGasMassFraction(
            alf, bet, producedDensity, rhoC,
            [&] { return source.fluidoP.FracMassHidra(pres, temp); },
            [&] { return downstream.flui.MasEspGas(pres, temp); });
    source.betIST = bet;
    pres = cell.pres;
    temp = cell.temp;
    alf = cell.alf;
    bet = cell.bet;
    rhog = cell.flui.MasEspGas(pres, temp);
    producedDensity = cell.flui.MasEspLiq(pres, temp);
    rhoC = cell.fluicol.MasEspFlu(pres, temp);
    if (source.modoTitulo == 0)
        source.titamb = alf * rhog /
                        (alf * rhog + (1 - alf) *
                         (bet * rhoC + (1 - bet) * producedDensity));
    else
        source.titamb = equilibriumGasMassFraction(
            alf, bet, producedDensity, rhoC,
            [&] { return cell.acsr.fontechk.fluidoPamb.FracMassHidra(pres, temp); },
            [&] { return cell.flui.MasEspGas(pres, temp); });
    source.betISamb = bet;
    source.VMas();
}

void applyVolumetricPumpSource(const SourceState &state, int ind) {
    Cel &cell = state.celula[ind];
    auto &source = cell.acsr.bvol;
    state.celula[ind + 1].fontemassLR = 0.;
    state.celula[ind + 1].fontemassCR = 0.;
    state.celula[ind + 1].fontemassGR = 0.;
    source.fluido = cell.flui;
    source.fluicol = cell.fluicol;
    if (fabs(source.freq) > 1) {
        double alfM = cell.alf;
        double betM = cell.bet;
        double presM = cell.pres;
        double tempM = cell.temp;
        double presM1 = cell.presR;
        double tempM1 = cell.tempR;
        source.vazmass(presM, tempM, presM1, tempM1, betM, alfM);
        cell.fontemassLR -= source.MLiqP;
        cell.fontemassCR -= source.MLiqC;
        cell.fontemassGR -= source.MGas;
        state.celula[ind + 1].fontemassLR += source.MLiqP;
        state.celula[ind + 1].fontemassCR += source.MLiqC;
        state.celula[ind + 1].fontemassGR += source.MGas;
    }
}

}  // namespace

void addMasterValveFlow(const SourceState &state, int ind) {
    Cel &cell = state.celula[ind];
    if (cell.acsr.chk.AreaGarg < (1e-3 + state.arq.master1.razareaativ) * cell.duto.area && cell.acsr.chk.AreaGarg > 1e-3 * cell.duto.area) {
        Cel &nextCell = state.celula[ind + 1];
        const double tE = cell.temp;
        const double alfE = cell.alf;
        const double betE = cell.bet;
        const double sense = 1.;

        double rholp = cell.flui.MasEspLiq(cell.pres, cell.temp);
        double rholc = cell.fluicol.MasEspFlu(cell.pres, cell.temp);
        double rholmix = (1 - betE) * rholp + betE * rholc;

        double alfJ = nextCell.alf;
        double betJ = nextCell.bet;
        double rholpJ = nextCell.flui.MasEspLiq(nextCell.pres, nextCell.temp);
        double rholcJ = nextCell.fluicol.MasEspFlu(nextCell.pres, nextCell.temp);
        double rholmixJ = (1 - betJ) * rholpJ + betJ * rholcJ;

        double cellHydrostaticPressureCorrection = sin(cell.duto.teta) * (0.5 * cell.dx) *
            (rholmix * (1 - alfE) + alfE * cell.flui.MasEspGas(cell.pres, cell.temp)) *
            kGravity / 98600.;
        double nextCellHydrostaticPressureCorrection = sin(nextCell.duto.teta) * (0.5 * nextCell.dx) *
            (rholmixJ * (1 - alfJ) + alfJ * nextCell.flui.MasEspGas(nextCell.pres, nextCell.temp)) *
            kGravity / 98600.;

        // The fluid crossing the valve is taken from the side at the higher pressure.
        const bool forwardFlow = (cell.pres - cellHydrostaticPressureCorrection) >
                                 (nextCell.pres + nextCellHydrostaticPressureCorrection);
        const auto inSituGasMassFraction = [](const Cel &side, double alf, double liquidDensity) {
            return alf * side.flui.MasEspGas(side.pres, side.temp) /
                   (side.flui.MasEspGas(side.pres, side.temp) * alf + liquidDensity * (1. - alf));
        };
        double masentrada = cell.MC;
        double massgas = cell.MC - cell.Mliqini;
        double tit;
        if (cell.acsr.chk.modoTitulo == 2) {
            if (fabs(masentrada) < 1e-9 && fabs(massgas) < 1e-9) {
                if (forwardFlow)
                    tit = inSituGasMassFraction(cell, alfE, rholmix);
                else
                    tit = inSituGasMassFraction(nextCell, alfJ, rholmixJ);
            } else {
                if ((massgas >= 0 && cell.Mliqini <= 0) || (massgas < 0 && cell.Mliqini == 0))
                    tit = 1.;
                else if (massgas <= 0 && cell.Mliqini > 0)
                    tit = 0.;
                else if (masentrada < 0)
                    tit = 1.;
                else
                    tit = fabs(massgas / masentrada);
                if (tit > 1)
                    tit = 1;
            }
        } else if (cell.acsr.chk.modoTitulo == 1) {
            if (forwardFlow)
                tit = equilibriumGasMassFraction(
                    alfE, betE, rholp, rholc,
                    [&] { return cell.flui.FracMassHidra(cell.pres, cell.temp); },
                    [&] { return cell.flui.MasEspGas(cell.pres, cell.temp); });
            else
                tit = equilibriumGasMassFraction(
                    alfJ, betJ, rholpJ, rholcJ,
                    [&] { return nextCell.flui.FracMassHidra(nextCell.pres, nextCell.temp); },
                    [&] { return nextCell.flui.MasEspGas(nextCell.pres, nextCell.temp); });
        } else if (forwardFlow) {
            tit = inSituGasMassFraction(cell, alfE, rholmix);
        } else {
            tit = inSituGasMassFraction(nextCell, alfJ, rholmixJ);
        }

        const double ypres = (nextCell.pres + nextCellHydrostaticPressureCorrection) / (cell.pres - cellHydrostaticPressureCorrection);
        const double masChk = cell.acsr.chk.vazmassSachd(
            ypres, cell.pres - cellHydrostaticPressureCorrection, tE, alfE,
            betE, tit, cell.flui, cell.fluicol);
        double maxSup = cell.acsr.chk.vazmaxSachd(
            cell.pres - cellHydrostaticPressureCorrection, tE, alfE,
            betE, tit, cell.flui, cell.fluicol);

        if (fabs(ypres) > fabs(cell.acsr.chk.razpres))
            maxSup = masChk;

        if (cell.acsr.chk.AreaGarg < (1e-3) * cell.duto.area || (cell.pres < nextCell.pres))
            maxSup = 0.;

        double masliq = sense * maxSup * (1. - tit);
        double masgas = sense * maxSup * tit;
        const double mastot = masliq + masgas;

        cell.fontemassLR += (-1 * masliq * (1 - betE) * rholp / rholmix);
        cell.fontemassCR += (-1 * masliq * betE * rholc / rholmix);
        cell.fontemassGR += (-1 * masgas);
        // Downstream, the produced fluid splits by its free-gas mass fraction there.
        double titH = cell.flui.FracMassHidra(nextCell.pres, nextCell.temp);
        if (cell.alf > 1. - 1e-5)
            titH = 1.;
        double masc = -cell.fontemassCR;
        masgas = (mastot - masc) * titH;
        masliq = mastot - masc - masgas;
        nextCell.fontemassLR += masliq;
        nextCell.fontemassCR += masc;
        nextCell.fontemassGR += masgas;
    }
}

void renewSourceTerms(const SourceState &state, int ind) {

    double cellPressure = state.celula[ind].pres;
    double tr = state.celula[ind].temp;
    if (ind == 0 ||
        (state.celula[ind - 1].acsr.tipo != kAccessoryChoke &&
         state.celula[ind - 1].acsr.tipo != kAccessoryVolumetricPump &&
         (ind < state.ncel || state.celula[state.ncel].acsr.tipo == kAccessoryInflowPerformance))) {
        state.celula[ind].fontemassLR = 0.;
        state.celula[ind].fontemassCR = 0.;
        state.celula[ind].fontemassGR = 0.;
    }

    double agua_consumida_Mw = 0.;
    double gas_consumido_Mg = 0.;

    consumeHydrateFormationMass(state, gas_consumido_Mg, agua_consumida_Mw, ind);
    if (state.celula[ind].acsr.tipo == kAccessoryGasInjection) {
        applyGasInjectionSource(state, ind, cellPressure, tr);
    }
    if (state.celula[ind].acsr.tipo == kAccessoryLiquidInjection) {
        applyLiquidInjectionSource(state, ind, cellPressure, tr);
    }
    if (state.celula[ind].acsr.tipo == kAccessoryInflowPerformance) {
        applyInflowPerformanceSource(state, ind, cellPressure, tr);
    }
    if (state.celula[ind].acsr.tipo == kAccessoryChoke) {
        state.celula[ind + 1].fontemassLR = 0.;
        state.celula[ind + 1].fontemassCR = 0.;
        state.celula[ind + 1].fontemassGR = 0.;
        if (state.modoPerm == 0)
            addMasterValveFlow(state, ind);
    }
    if (state.celula[ind].acsr.tipo == kAccessoryVolumetricPump) {
        applyVolumetricPumpSource(state, ind);
    }
    refreshChokeMultipleAndPorousSources(state, ind);

    if (state.celula[ind].acsr.tipo == kAccessoryRecirculationUpstream) {
        refreshRecirculationFlow(state, ind);
        Cel &cell = state.celula[ind];
        const Cel &downstreamLeg = state.celula[cell.acsr.indJusRecic];
        const auto &source = downstreamLeg.acsr.fontechk;
        double massTot = source.masP + source.masC + source.masG;
        if (cell.pres > downstreamLeg.pres) {
            cell.fontemassLR -= source.masP;
            cell.fontemassCR -= source.masC;
            cell.fontemassGR -= source.masG;
        } else {
            // Reverse flow: the produced fluid splits by its free-gas mass fraction here.
            double titH = source.fluidoP.FracMassHidra(cell.pres, cell.temp);
            cell.fontemassCR -= source.masC;
            cell.fontemassGR -= (massTot - source.masC) * titH;
            cell.fontemassLR -= (massTot - source.masC) * (1. - titH);
        }
    }
    if (state.celula[ind].acsr.tipo == kAccessoryRecirculationDownstream) {
        Cel &cell = state.celula[ind];
        const Cel &upstreamLeg = state.celula[cell.acsr.indMonRecic];
        const auto &source = cell.acsr.fontechk;
        if (cell.pres >= upstreamLeg.pres) {
            cell.fontemassLR += source.masP;
            cell.fontemassCR += source.masC;
            cell.fontemassGR += source.masG;
        } else {
            // Reverse flow: the produced fluid splits by its free-gas mass fraction here.
            double massTot = source.masP + source.masC + source.masG;
            double titH = source.fluidoPamb.FracMassHidra(cell.pres, cell.temp);
            cell.fontemassCR += source.masC;
            cell.fontemassGR += (massTot - source.masC) * titH;
            cell.fontemassLR += (massTot - source.masC) * (1. - titH);
        }
    }

    const bool hydrateModel = state.arq.calculaEnvelope == 1 && (state.arq.tipoHmodel == 2 || state.arq.tipoHmodel == 3);
    const double minimumWaterCut = state.arq.tipoHmodel == 3 ? 1e-14 : 1e-12;
    if (hydrateModel && state.celula[ind].flui.BSW > minimumWaterCut && (*state.vg1dSP).lixo5 > 0.01) {
        state.celula[ind].fontemassLR -= (agua_consumida_Mw / (*state.vg1dSP).lixo5);
        state.celula[ind].fontemassGR -= (gas_consumido_Mg / (*state.vg1dSP).lixo5);
    }
}

}  // namespace sisprod::sources
