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
    source.titT = alf * rhog /
                  (alf * rhog + (1 - alf) *
                   (betM * complementaryLiquidDensity + (1 - betM) * producedLiquidDensity));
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
    source.pW.val[0] = cell.pres;
    // Use the next array cell's fluid at this cell's pressure and temperature.
    double vfw = inSituWaterFraction(cell, state.celula[cellIndex + 1]);
    source.sWPoc = vfw * (1. - source.satAconat) + source.satAconat;
    source.Pint = cell.pres;
    if (state.modoPerm == 0)
        source.avancoPressao();
    else
        source.pseudoTrans();
    cell.fontemassLR = source.fluxIni + source.fluxIniA;
    cell.fontemassCR = 0.;
    cell.fontemassGR = source.fluxIniG;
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

void applyInflowPerformanceSource(const SourceState &state, int ind, double pr, double tr) {
    Cel &cell = state.celula[ind];
    auto &source = cell.acsr.ipr;
    if (source.ICV != 0) {
        double annulusPressure = -1.;
        if (state.vg1dSP->lixo5 > 0.)
            annulusPressure = source.presAnul;
        source.VMasICV(pr, tr, cell.alf, cell.bet,
                       cell.flui, cell.fontemassGR, cell.fontemassLR, annulusPressure);
        return;
    }
    if (pr < source.Pres) {
        cell.fontemassLR += source.MasL(pr, tr);
        cell.fontemassCR = 0.;
        cell.fontemassGR += source.MasG(pr, tr);
    } else {
        double tit;
        tit = cell.alf * cell.flui.MasEspGas(pr, tr) /
              (cell.alf * cell.flui.MasEspGas(pr, tr) +
               (1. - cell.alf) * (1. - cell.bet) * cell.flui.MasEspLiq(pr, tr) +
               (1. - cell.alf) * cell.bet * cell.fluicol.MasEspFlu(pr, tr));
        cell.fontemassLR += (1. - cell.alf) * (1. - cell.bet) * source.VMas(pr, tr) * cell.flui.MasEspLiq(pr, tr);
        cell.fontemassCR += (1. - cell.alf) * cell.bet * source.VMas(pr, tr) * cell.fluicol.MasEspFlu(pr, tr);
        cell.fontemassGR += 1 * cell.alf * source.VMas(pr, tr) * cell.flui.MasEspGas(pr, tr);
        source.deriP *= (1. - cell.alf) * (1. - cell.bet) * cell.flui.MasEspLiq(pr, tr);
        source.deriC *= (1. - cell.alf) * cell.bet * cell.fluicol.MasEspFlu(pr, tr);
        source.deriG *= 1 * cell.alf * cell.flui.MasEspGas(pr, tr);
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
    source.titT = alf * rhog /
                  (alf * rhog + (1 - alf) *
                   (bet * rhoC + (1 - bet) * producedDensity));
    source.betIST = bet;
    pres = cell.pres;
    temp = cell.temp;
    alf = cell.alf;
    bet = cell.bet;
    rhog = cell.flui.MasEspGas(pres, temp);
    producedDensity = cell.flui.MasEspLiq(pres, temp);
    rhoC = cell.fluicol.MasEspFlu(pres, temp);
    source.titamb = alf * rhog /
                    (alf * rhog + (1 - alf) *
                     (bet * rhoC + (1 - bet) * producedDensity));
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

        double masentrada = cell.MC;
        double massgas = cell.MC - cell.Mliqini;
        double tit;
        if (fabs(masentrada) < 1e-9 && fabs(massgas) < 1e-9) {
            tit = alfE * cell.flui.MasEspGas(cell.pres, cell.temp) / (cell.flui.MasEspGas(cell.pres, cell.temp) * alfE + rholmix * (1. - alfE));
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

        const double masliq = sense * maxSup * (1. - tit);
        const double masgas = sense * maxSup * tit;

        cell.fontemassLR += (-1 * masliq * (1 - betE) * rholp / rholmix);
        cell.fontemassCR += (-1 * masliq * betE * rholc / rholmix);
        cell.fontemassGR += (-1 * masgas);

        nextCell.fontemassLR += (masliq * (1 - betE) * rholp / rholmix);
        nextCell.fontemassCR += (masliq * betE * rholc / rholmix);
        nextCell.fontemassGR += (masgas);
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
        const auto &source = state.celula[cell.acsr.indJusRecic].acsr.fontechk;
        cell.fontemassLR -= source.masP;
        cell.fontemassCR -= source.masC;
        cell.fontemassGR -= source.masG;
    }
    if (state.celula[ind].acsr.tipo == kAccessoryRecirculationDownstream) {
        Cel &cell = state.celula[ind];
        const Cel &upstreamLeg = state.celula[cell.acsr.indMonRecic];
        cell.fontemassLR -= upstreamLeg.fontemassLR;
        cell.fontemassCR -= upstreamLeg.fontemassCR;
        cell.fontemassGR -= upstreamLeg.fontemassGR;
    }

    const bool hydrateModel = state.arq.calculaEnvelope == 1 && (state.arq.tipoHmodel == 2 || state.arq.tipoHmodel == 3);
    const double minimumWaterCut = state.arq.tipoHmodel == 3 ? 1e-14 : 1e-12;
    if (hydrateModel && state.celula[ind].flui.BSW > minimumWaterCut && (*state.vg1dSP).lixo5 > 0.01) {
        state.celula[ind].fontemassLR -= (agua_consumida_Mw / (*state.vg1dSP).lixo5);
        state.celula[ind].fontemassGR -= (gas_consumido_Mg / (*state.vg1dSP).lixo5);
    }
}

}  // namespace sisprod::sources
