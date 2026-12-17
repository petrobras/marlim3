#include "SisProdThermal.h"
#include "SisProdGasLift.h"
#include "SisProdGasLiftInternal.h"

#include "Leitura.h"
#include "SisProdConstants.h"
#include "Matriz.h"
#include "Vetor.h"
#include "celulaGas.h"
#include "celula3.h"
#include "chokegas.h"
#include "UnitConversions.h"

#include <algorithm>
#include <cmath>
#include <numbers>

namespace sisprod::gaslift {

// Unloading the completion fluid through the gas-lift valves.

void computeGasUnloadingHydrostatics(const GasLiftState &state) {
    double pmed = unloadingStartPressure(state);
    if (state.arq.controDesc == 1)
        state.presiniG = state.arq.presIniDescG;

    CelG &inletCell = state.celulaG[0];
    CelG &secondCell = state.celulaG[1];
    inletCell.presL = pmed;
    inletCell.pres = pmed;
    inletCell.presini = pmed;
    secondCell.presL = pmed;
    double tmed = inletCell.calor.Textern1;
    inletCell.tempL = tmed;
    inletCell.temp = tmed;
    secondCell.tempL = tmed;
    double rho0 = inletCell.flui.MasEspGas(pmed, tmed);
    inletCell.u1L = inletCell.duto.area * rho0;
    inletCell.u1LL = inletCell.u1L;
    secondCell.u1LL = inletCell.u1L;
    inletCell.VGasL = 0;
    inletCell.VGasR = 0;
    secondCell.VGasL = 0;
    inletCell.massfonteCH = 0.;
    for (int i = 1; i <= state.ncelGas; i++) {
        CelG &cell = state.celulaG[i];
        CelG &left = state.celulaG[i - 1];
        const double dx0 = 0.5 * cell.dxL;
        const double dx1 = 0.5 * cell.dx0;
        pmed -= unloadingHalfCellHead(rho0, dx0, left.duto.teta);
        tmed = cell.calor.Textern1;
        const double rho1 = i < state.celInter
                                        ? cell.flui.MasEspGas(pmed, tmed)
                                        : cell.MasEspFlu(pmed, tmed);
        pmed -= unloadingHalfCellHead(rho1, dx1, cell.duto.teta);
        rho0 = rho1;

        cell.pres = pmed;
        cell.presini = pmed;
        left.presR = pmed;
        cell.temp = tmed;
        left.tempR = tmed;
        cell.u1L = cell.duto.area * rho0;
        left.u1R = cell.u1L;
        cell.VGasR = 0;
        left.VGasRR = 0;
        cell.massfonteCH = 0.;
        if (i < state.ncelGas) {
            CelG &right = state.celulaG[i + 1];
            right.presL = pmed;
            right.tempL = tmed;
            right.u1LL = cell.u1L;
            right.VGasL = 0;
        }
    }
}

void computeProductionUnloadingHydrostatics(const GasLiftState &state) {
    Cel &inletCell = state.celula[0];
    Cel &secondCell = state.celula[1];
    clearMassSources(inletCell);
    const bool inletBelowInterface = 0 <= state.arq.celdescargaP;
    setUnloadingPhase(inletCell, inletBelowInterface);
    copyPhaseToRightNeighbour(inletCell, secondCell);
    double pmed = inletCell.acsr.ipr.Pres;
    inletCell.presL = pmed;
    inletCell.pres = pmed;
    inletCell.presini = pmed;
    inletCell.presauxL = pmed;
    double tmed = inletCell.calor.Textern1;
    inletCell.tempL = tmed;
    inletCell.temp = tmed;
    inletCell.tempini = tmed;
    double rho0 = inletBelowInterface ? inletCell.fluicol.MasEspFlu(pmed, tmed)
                                             : inletCell.flui.MasEspGas(pmed, tmed);
    double rho1 = inletCell.fluicol.MasEspFlu(pmed, tmed);

    inletCell.FW = 0;
    inletCell.FWini = 0;
    inletCell.arranjo = 0;
    inletCell.QLL = 0;
    secondCell.QLL = inletCell.QLL;
    inletCell.QL = 0;
    inletCell.QG = 0;
    inletCell.rpL = rho1;
    inletCell.rpC = rho1;
    inletCell.rcL = rho1;
    inletCell.rcC = rho1;

    inletCell.MC = 0.;
    inletCell.ML = 0.;
    secondCell.ML = inletCell.MC;
    inletCell.Mliqini = inletCell.MC;
    secondCell.MliqiniL = inletCell.MC;
    inletCell.MliqiniL = inletCell.MC;

    inletCell.rpLi = rho1;
    inletCell.rpCi = rho1;
    inletCell.rcLi = rho1;
    inletCell.rcCi = rho1;

    for (int i = 1; i <= state.ncel; i++) {
        Cel &cell = state.celula[i];
        Cel &left = state.celula[i - 1];
        const bool belowInterface = i <= state.arq.celdescargaP;
        const double dx0 = 0.5 * cell.dxL;
        const double dx1 = 0.5 * cell.dx;
        pmed -= unloadingHalfCellHead(rho0, dx0, left.duto.teta);
        tmed = cell.calor.Textern1;
        double taux =
            (dx0 * left.temp + dx1 * tmed) / (dx0 + dx1);
        cell.presaux = pmed;
        left.presauxR = cell.presaux;
        if (belowInterface)
            rho1 = cell.fluicol.MasEspFlu(pmed, tmed);
        else
            rho1 = cell.flui.MasEspGas(pmed, tmed);
        pmed -= unloadingHalfCellHead(rho1, dx1, cell.duto.teta);
        rho0 = rho1;

        cell.presL = left.pres;
        cell.pres = pmed;
        left.presR = pmed;
        cell.presini = pmed;
        cell.presLini = left.presini;
        cell.presauxL = left.presaux;
        cell.tempL = left.temp;
        cell.temp = tmed;
        left.tempR = tmed;
        cell.tempini = tmed;

        cell.FW = 0;
        cell.FWini = 0;
        cell.arranjo = 0;
        cell.QL = 0;
        left.QLR = cell.QL;
        cell.QG = 0;
        cell.rpL = rho1;
        cell.rpC = rho1;
        left.rpR = cell.rpC;
        cell.rcL = rho1;
        cell.rcC = rho1;
        left.rcR = cell.rcC;

        const double rhoaux = belowInterface
                                               ? cell.fluicol.MasEspFlu(cell.presaux, taux)
                                               : inletCell.flui.MasEspGas(cell.presaux, taux);
        cell.rpCi = rhoaux;
        left.rpRi = rhoaux;
        cell.rcCi = rhoaux;
        left.rcRi = rhoaux;

        clearMassSources(cell);
        setUnloadingPhase(cell, belowInterface);
        copyPhaseToLeftNeighbour(cell, left);

        if (i < state.ncel) {
            Cel &right = state.celula[i + 1];
            right.QLL = cell.QL;
            right.rpLi = rhoaux;
            right.rcLi = rhoaux;
            copyPhaseToRightNeighbour(cell, right);
        }
    }
}

double searchUnloadingInjectionPressure(const GasLiftState &state) {
    if (state.arq.descarga != 1) {
        state.pGSup = std::max(state.pGSup * kRelaxationDownFactor, state.arq.presMinDesc);
        relaxTowards(state.presiniG, state.arq.presIniDesc);
        return 0.;
    }
    const double simulationTime = state.vg1dSP->lixo5;
    if (simulationTime > state.arq.tempoLatenciaDesc) {
        const UnloadingValve valve = selectUnloadingValve(state);
        recordUnloadingSample(state, valve.flowRate);
        const double controlledFlowRate = kCurrentFlowWeight * valve.flowRate + (1. - kCurrentFlowWeight) *
                                                                                    state.vazmedDesc /
                                                                                    state.tempmedDEsc;
        computeMaximumSeparatorPressure(state);
        correctInjectionPressure(state, controlledFlowRate, valve.index);
        if (state.posicVGLG[valve.index] >= state.celInter)
            correctSeparatorPressure(state, controlledFlowRate, valve.index);
        return valve.flowRate;
    }
    // Before the control starts, the separator pressure ramps down to the unloading's minimum, and the injection
    // pressure holds its initial value.
    const double rampEnd = kSeparatorRampLatencyFraction * state.arq.tempoLatenciaDesc;
    if (simulationTime < rampEnd) {
        const double columnTopPressure = state.celula[state.ncel].pres;
        state.pGSup = columnTopPressure - (columnTopPressure - state.arq.presMinDesc) *
                                                          state.celula[0].dt / (rampEnd - simulationTime);
    } else {
        state.pGSup = state.arq.presMinDesc;
    }
    state.presiniG = state.arq.presIniDescG;
    return 0.;
}

UnloadingValve selectUnloadingValve(const GasLiftState &state) {
    UnloadingValve selected{0., 0};
    const int valveCount = state.arq.nvalvgas;
    for (int valveIndex = 0; valveIndex < valveCount; valveIndex++) {
        const int gasValveCell = state.posicVGLG[valveIndex];
        if (gasValveCell <= state.celInter)
            continue;
        const CelG &valveCell = state.celulaG[gasValveCell];
        const double completionFluidDensity = valveCell.MasEspFlu(valveCell.pres, valveCell.temp);
        const double massFlowRate = primeValveMassSource<kUnloadingThroughValve>(
            state, valveIndex, valveCell, state.celula[state.posicVGLP[valveIndex]]);
        const double candidateFlowRate = massFlowRate / completionFluidDensity;
        if (candidateFlowRate > selected.flowRate)
            selected = {candidateFlowRate, valveIndex};
    }
    return selected;
}

void recordUnloadingSample(const GasLiftState &state, double maximumFlowRate) {
    if (std::ssize(state.dtDesc) > state.unloadingSampleCapacity ||
        state.tempmedDEsc > state.tempMedContDesc) {
        state.tempmedDEsc -= state.dtDesc[0];
        state.dtDesc.erase(state.dtDesc.begin());
        state.vazmedDesc -= state.vazmaxMedDesc[0];
        state.vazmaxMedDesc.erase(state.vazmaxMedDesc.begin());
    }

    const double sample = maximumFlowRate * state.dt;
    state.vazmaxMedDesc.push_back(sample);
    state.vazmedDesc += sample;
    state.dtDesc.push_back(state.dt);
    state.tempmedDEsc += state.dt;
}

void computeMaximumSeparatorPressure(const GasLiftState &state) {
    double pmed = state.pGSup;
    double maximumPressure = kUnboundedUnloadingPressure;
    for (int i = state.ncel; i >= 0; i--) {
        Cel &cell = state.celula[i];
        const double tmed = cell.temp;
        const double A1 = cell.duto.area;
        const double S1 = cell.duto.peri;
        const double dx1 = cell.dx;
        const double rhoG = cell.flui.MasEspGas(pmed, tmed);
        const double rhoP = cell.flui.MasEspLiq(pmed, tmed);
        const double rhoC = cell.fluicol.MasEspFlu(pmed, tmed);
        const double viscG = cell.flui.ViscGas(pmed, tmed);
        const double viscP = cell.flui.ViscOleo(pmed, tmed);
        const double viscC = cell.fluicol.VisFlu(pmed, tmed);
        const double alf = cell.alf;
        const double bet = cell.bet;
        double rholiq =
            bet * rhoC + (1. - bet) * rhoP;
        double viscliq =
            bet * viscC + (1. - bet) * viscP;
        const double rhomix = alf * rhoG + (1. - alf) * rholiq;
        const double viscmix = alf * viscG + (1. - alf) * viscliq;
        const double vel1 = cell.QL / (A1 * rholiq) + cell.QG / (A1 * rhoG);
        double f1 = 0.;
        if (fabs(vel1) > kStillMixtureVelocity) {
            const double re1 = cell.Rey(characteristicDiameter(cell.duto.revest, cell.duto.a, A1, S1),
                                             vel1, rhomix, viscmix);
            f1 = cell.fric(re1, cell.duto.rug / cell.duto.a);
        }
        const double tens1 = f1 * rhomix * vel1 * fabs(vel1) / 2.;
        pmed -= (-kGravity * rhomix * sin(cell.duto.teta) - tens1 * S1 / A1) *
                        dx1 / units::kPascalPerKgfPerCm2;
        if (cell.acsr.tipo == kAccessoryInflowPerformance) {
            const double auxpresmax = cell.acsr.ipr.Pres - (pmed - state.pGSup);
            maximumPressure = std::min(maximumPressure, auxpresmax);
        }
    }
    state.arq.presMaxDesc = maximumPressure;
}

void correctInjectionPressure(const GasLiftState &state, double flowRate, int ivalv) {
    const Ler &input = state.arq;
    const bool separatorAtMaximum = state.pGSup >= input.presMaxDesc * kReachedMaximumPressureFactor;
    const bool separatorAtMinimum = state.pGSup <= input.presMinDesc * kReachedMinimumPressureFactor;
    if (separatorAtMaximum && flowRate > kUnloadingUpperBandEdge * input.vazDescControl &&
        state.celulaG[0].VGasR > 0.) {
        const double pressureCorrection =
            limitedCorrection(unloadingPressureCorrection(state, flowRate, ivalv, kUnloadingUpperBandEdge, -1),
                              state.presiniG, state.celula[0].dt);
        state.presiniG = std::max(state.presiniG + pressureCorrection, input.presMinDescG);
    } else if (flowRate <= kUnloadingLowerBandEdge * input.vazDescControl && separatorAtMinimum) {
        const double pressureCorrection =
            limitedCorrection(unloadingPressureCorrection(state, flowRate, ivalv, kUnloadingLowerBandEdge, 1),
                              state.presiniG, state.celula[0].dt);
        state.presiniG = std::min(state.presiniG + pressureCorrection, input.presMaxDescG);
    }
}

void correctSeparatorPressure(const GasLiftState &state, double flowRate, int valveIndex) {
    if (state.celula[state.ncel - 1].MC > 0.0) {
        if (flowRate > kUnloadingUpperBandEdge * state.arq.vazDescControl) {
            const double pressureCorrection = limitedCorrection(
                unloadingPressureCorrection(state, flowRate, valveIndex, kUnloadingUpperBandEdge, -1),
                state.pGSup, state.celula[0].dt);
            state.pGSup = std::min(state.pGSup - pressureCorrection, state.arq.presMaxDesc);
        } else if (flowRate <= kUnloadingLowerBandEdge * state.arq.vazDescControl) {
            const double pressureCorrection = limitedCorrection(
                unloadingPressureCorrection(state, flowRate, valveIndex, kUnloadingLowerBandEdge, 1),
                state.pGSup, state.celula[0].dt);
            state.pGSup = std::max(state.pGSup - pressureCorrection, state.arq.presMinDesc);
        }
    } else {
        state.pGSup = std::max(
            state.pGSup * (1 - kSeparatorPressureDecayPerSecond * state.dt), state.arq.presMinDesc);
    }
}

double unloadingPressureCorrection(const GasLiftState &state, double maximumFlowRate, int ivalv, double factor,
                                   int sinal) {
    const int iG = state.posicVGLG[ivalv];
    ChokeGas &choke = state.chokeVGL[ivalv];
    const CelG &valveCell = state.celulaG[iG];
    choke.presEstag = valveCell.pres;
    choke.tempEstag = valveCell.temp;
    const double rho0 = valveCell.MasEspFlu(choke.presEstag, choke.tempEstag);
    const double massica = (factor * state.arq.vazDescControl - maximumFlowRate) * rho0;
    const double throatMassFlux = massica / choke.areagarg;
    const double precorr =
        throatMassFlux * throatMassFlux / (2. * rho0 * 98066.52);
    return sinal * precorr;
}

void solveUnloading(const GasLiftState &state, const thermal::ThermalState &dependencies) {
    for (int gasCellIndex = state.celInter; gasCellIndex <= state.ncelGas; gasCellIndex++) {
        CelG &cell = state.celulaG[gasCellIndex];
        CelG &left = state.celulaG[gasCellIndex - 1];
        const double dx0 = 0.5 * cell.dxL;
        const double dx1 = 0.5 * cell.dx0;
        const double RgasR = cell.razInter <= kMidCellInterfaceRatio ? 2 * cell.razInter : 1.;
        const double RgasL =
            left.razInter >= kMidCellInterfaceRatio ? 2 * (left.razInter - kMidCellInterfaceRatio) : 0.;
        const double LGasL = dx0 * RgasL;
        const double LGasR = dx1 * RgasR;
        const double LLiqL = dx0 - LGasL;
        const double LLiqR = dx1 - LGasR;
        const double temp = left.temp;
        const double pres = left.pres;
        double rhoL = cell.MasEspFlu(pres, temp);
        const double viscL = cell.VisFlu(pres, temp);
        double rhoG = cell.flui.MasEspGas(pres, temp);
        const double viscG = cell.flui.ViscGas(pres, temp);
        const double carryingDensity = cell.razInter > state.vg1dSP->localtiny ? rhoG : rhoL;
        const double vel1 = cell.VGasL / (carryingDensity * left.duto.area);
        const double vel2 = cell.VGasL / (carryingDensity * cell.duto.area);
        const double re1L =
            left.Rey(characteristicDiameter(left.duto.revest, left.duto.a, left.duto.area, left.duto.peri),
                     vel1, rhoL, viscL);
        const double re2L =
            cell.Rey(characteristicDiameter(cell.duto.revest, cell.duto.a, cell.duto.area, cell.duto.peri),
                     vel2, rhoL, viscL);
        const double re1G =
            left.Rey(characteristicDiameter(left.duto.revest, left.duto.a, left.duto.area, left.duto.peri),
                     vel1, rhoG, viscG);
        const double re2G =
            cell.Rey(characteristicDiameter(cell.duto.revest, cell.duto.a, cell.duto.area, cell.duto.peri),
                     vel2, rhoG, viscG);
        const double f1L = left.fric(re1L, left.duto.rug / left.duto.a) * LLiqL;
        const double f2L = cell.fric(re2L, cell.duto.rug / cell.duto.a) * LLiqR;
        const double hidro1L = (kGravity * sin(left.duto.teta) * rhoL) * LLiqL;
        const double hidro2L = (kGravity * sin(cell.duto.teta) * rhoL) * LLiqR;
        const double f1G = left.fric(re1G, left.duto.rug / left.duto.a) * LGasL;
        const double f2G = cell.fric(re2G, cell.duto.rug / cell.duto.a) * LGasR;
        const double hidro1G = (kGravity * sin(left.duto.teta) * rhoG) * LGasL;
        const double hidro2G = (kGravity * sin(cell.duto.teta) * rhoG) * LGasR;
        cell.pres = left.pres + (-0.5 * (f1L * rhoL + f1G * rhoG) *
                                     vel1 * fabs(vel1) * left.duto.peri / left.duto.area -
                                 0.5 * (f2L * rhoL + f2G * rhoG) *
                                     vel2 * fabs(vel2) * cell.duto.peri / cell.duto.area -
                                 hidro1L - hidro2L - hidro1G - hidro2G) /
                                    98066.52;
        cell.presL = left.pres;
        left.presR = cell.pres;

        thermal::computeDischargeTemperature(dependencies, gasCellIndex);

        cell.u1L = ((1. - cell.razInter) * cell.MasEspFlu(cell.pres, cell.temp) +
                    cell.razInter * cell.flui.MasEspGas(pres, temp)) *
                   cell.duto.area;
        left.u1R = cell.u1L;
        cell.u1LL = left.u1L;
    }

    double Qtotal = 0.;
    for (int i = state.celInter; i <= state.ncelGas; i++) {
        const CelG &cell = state.celulaG[i];
        const double cellTemperature = cell.temp;
        const double pres = cell.pres;
        const double rhoL = cell.MasEspFlu(pres, cellTemperature);
        const double rhoG = cell.flui.MasEspGas(pres, cellTemperature);
        Qtotal += sourceVolumeFlowRate(cell, rhoL, rhoG);
    }
    CelG &interfaceGasCell = state.celulaG[state.celInter];
    const double interfaceTemperature = interfaceGasCell.temp;
    const double interfacePressure = interfaceGasCell.pres;
    const double interfaceGasDensity = interfaceGasCell.flui.MasEspGas(interfacePressure, interfaceTemperature);
    interfaceGasCell.VGasL = Qtotal * interfaceGasDensity;
    state.celulaG[state.celInter - 1].VGasR = interfaceGasCell.VGasL;
    state.celulaG[state.celInter - 2].VGasRR = interfaceGasCell.VGasL;
    for (int i = state.celInter; i <= state.ncelGas; i++) {
        CelG &cell = state.celulaG[i];
        CelG &left = state.celulaG[i - 1];
        const double cellTemperature = cell.temp;
        const double pres = cell.pres;
        const double rhoL = cell.MasEspFlu(pres, cellTemperature);
        const double rhoG = cell.flui.MasEspGas(pres, cellTemperature);
        Qtotal -= sourceVolumeFlowRate(cell, rhoL, rhoG);
        if (i < state.ncelGas) {
            CelG &right = state.celulaG[i + 1];
            right.VGasL = Qtotal * rhoL;
            cell.VGasR = right.VGasL;
        } else
            cell.VGasR = 0.;
        left.VGasRR = cell.VGasL;
    }

    const CelG &nextGasCell = state.celulaG[state.celInter + 1];
    state.velInter =
        nextGasCell.VGasL / (nextGasCell.MasEspFlu(nextGasCell.pres, nextGasCell.temp) * interfaceGasCell.duto.area);
}

void advanceInterface(const GasLiftState &state) {
    CelG &cell = state.celulaG[state.celInter];
    cell.razInter = (cell.razInterIni * cell.dx0 + state.velInter * state.dt) / cell.dx0;
    if (state.celInter == (state.ncelGas - 1) && cell.razInter >= kInterfaceHandoverRatio) {
        handOverInterface(state);
        return;
    }
    if (state.arq.descarga != 1)
        return;

    // The ratio snaps to the face it reached; when it crossed the face during the step, the interface time step is
    // shortened to the crossing.
    const double tiny = state.vg1dSP->localtiny;
    if (cell.razInter < -tiny) {
        const double dtaux = -cell.razInterIni * cell.dx0 / state.velInter;
        if (dtaux > tiny)
            state.dtInter = dtaux;
        cell.razInter = 0.;
    } else if (cell.razInter <= tiny) {
        cell.razInter = 0.;
    } else if (cell.razInter > 1. + tiny) {
        const double dtaux = (1. - cell.razInterIni) * cell.dx0 / state.velInter;
        if (dtaux > tiny)
            state.dtInter = dtaux;
        cell.razInter = 1.;
    } else if (cell.razInter >= 1. - tiny) {
        cell.razInter = 1.;
    }

    if (fabs(cell.razInter) < tiny && state.velInter < -fabs(tiny)) {
        cell.razInter = 0.;
        if (state.celInter > 0) {
            state.celInter--;
            state.celulaG[state.celInter].razInter = 1.;
        }
    } else if (fabs(cell.razInter - 1.) < tiny && state.velInter > tiny) {
        cell.razInter = 1.;
        if (state.celInter < state.ncelGas) {
            state.celInter++;
            state.celulaG[state.celInter].razInter = 0.;
        }
    }
}

void handOverInterface(const GasLiftState &state) {
    CelG &interfaceGasCell = state.celulaG[state.celInter];
    CelG &leftGasCell = state.celulaG[state.celInter - 1];
    // The interface cell is the last but one: its right neighbour is the end of the gas line.
    CelG &rightGasCell = state.celulaG[state.celInter + 1];

    const double interfaceGasDensity = interfaceGasCell.flui.MasEspGas(interfaceGasCell.pres, interfaceGasCell.temp);
    const double interfaceLiquidDensity = interfaceGasCell.MasEspFlu(interfaceGasCell.pres, interfaceGasCell.temp);
    interfaceGasCell.VGasR = interfaceGasCell.VGasR * interfaceGasDensity / interfaceLiquidDensity;
    interfaceGasCell.u1L = interfaceGasCell.duto.area * interfaceGasDensity;
    leftGasCell.u1R = interfaceGasCell.u1L;
    leftGasCell.VGasRR = interfaceGasCell.VGasR;
    rightGasCell.u1LL = interfaceGasCell.u1L;
    rightGasCell.VGasL = interfaceGasCell.VGasR;

    interfaceGasCell.razInter = 1.0;
    rightGasCell.razInter = 1.0;

    rightGasCell.presini = rightGasCell.pres;
    const double outletGasDensity = rightGasCell.flui.MasEspGas(rightGasCell.pres, rightGasCell.temp);
    const double outletLiquidDensity = rightGasCell.MasEspFlu(rightGasCell.pres, rightGasCell.temp);
    rightGasCell.VGasR = 0 * rightGasCell.VGasR * outletGasDensity / outletLiquidDensity;
    rightGasCell.u1L = rightGasCell.duto.area * outletGasDensity;
    rightGasCell.u1R = rightGasCell.duto.area * outletGasDensity;
    interfaceGasCell.u1R = rightGasCell.u1L;
    interfaceGasCell.VGasRR = rightGasCell.VGasR;

    state.celInter = kNoInterfaceCell;
    state.arq.descarga = 0;
}

double unloadingStartPressure(const GasLiftState &state) {
    const Ler &input = state.arq;
    if (input.controDesc == 1)
        return input.presIniDescG;
    // The configured condition, not the first gas cell's: the cells are being given their initial state here.
    if (input.controDesc == 0 && input.gasinj.tipoCC == kGasInletInjectionPressure)
        return input.gasinj.presinj[0];
    return kDefaultUnloadingStartPressure;
}

double unloadingHalfCellHead(double density, double halfLength, double inclination) {
    return density * kGravityUnloadingVariant * halfLength * sin(inclination) / 98066.52;
}

void clearMassSources(Cel &cell) {
    cell.massfonteCH = 0;
    cell.fontemassCL = 0;
    cell.fontemassLL = 0;
    cell.fontemassGL = 0;
    cell.fontemassCR = 0;
    cell.fontemassLR = 0;
    cell.fontemassGR = 0;
}

void setUnloadingPhase(Cel &cell, bool belowInterface) {
    cell.alf = belowInterface ? 0. : 1.;
    cell.bet = belowInterface ? 1. : 0.;
    cell.betI = cell.bet;
    cell.alfini = cell.alf;
    cell.betini = cell.bet;
    cell.alfPigD = cell.alf;
    cell.betPigD = cell.bet;
    cell.alfPigE = cell.alf;
    cell.betPigE = cell.bet;
}

void copyPhaseToLeftNeighbour(const Cel &cell, Cel &left) {
    left.betR = cell.bet;
    left.betRini = cell.bet;
    left.alfR = cell.alf;
    left.alfRini = cell.alf;
}

void copyPhaseToRightNeighbour(const Cel &cell, Cel &right) {
    right.alfL = cell.alf;
    right.betL = cell.bet;
    right.betLI = cell.bet;
    right.alfLini = cell.alf;
    right.betLini = cell.bet;
}

void relaxTowards(double &pres, double target) {
    if (pres > target)
        pres = std::max(pres * kRelaxationDownFactor, target);
    else if (pres < target)
        pres = std::min(pres * kRelaxationUpFactor, target);
}

double limitedCorrection(double correction, double pressure, double timeStep) {
    const double limit = kMaximumUnloadingCorrectionPerSecond * pressure * timeStep;
    if (fabs(correction) > limit)
        return (fabs(correction) / correction) * limit;
    return correction;
}

double sourceVolumeFlowRate(const CelG &cell, double liquidDensity, double gasDensity) {
    return cell.razInter > kMidCellInterfaceRatio ? cell.massfonteCH / gasDensity : cell.massfonteCH / liquidDensity;
}

// The gas line in the transient.

void solveGasLine(const GasLiftState &state, const thermal::ThermalState &dependencies) {
    if (state.arq.lingas <= 0)
        return;

    updateTransientGasValves(state);
    for (int valveIndex = 0; valveIndex < state.arq.nvalvgas; valveIndex++) {
        const int productionValveCell = state.posicVGLP[valveIndex];
        const int gasValveCell = state.posicVGLG[valveIndex];
        Cel &productionCell = state.celula[productionValveCell];
        CelG &valveCell = state.celulaG[gasValveCell];
        const ChokeGas &choke = state.chokeVGL[valveIndex];
        const bool valveDischargesGas =
            gasValveCell < state.celInter ||
            (gasValveCell == state.celInter && valveCell.razInter > kMidCellInterfaceRatio);
        if (valveDischargesGas) {
            productionCell.acsr.injg.QGas =
                valveCell.massfonteCH * units::kSecondsPerDay /
                valveCell.flui.MasEspGas(kStandardPressureKgfPerCm2, kStandardTemperatureCelsius);
            productionCell.acsr.injg.tipoflu = kInjectedGas;
            productionCell.acsr.injg.temp = injectedGasTemperature(state, dependencies, valveIndex, productionCell);
        } else {
            productionCell.acsr.injg.QGas = valveCell.massfonteCH;
            productionCell.acsr.injg.tipoflu = kInjectedCompletionFluid;
            productionCell.acsr.injg.temp = choke.tempEstag;
        }
        recordValveState(valveCell, choke);
    }
    advanceGasSubStep(state, dependencies);
}

void updateTransientGasValves(const GasLiftState &state) {
    const int valveCount = state.arq.nvalvgas;
    for (int gasCellIndex = state.celInter; gasCellIndex <= state.ncelGas; gasCellIndex++)
        state.celulaG[gasCellIndex].massfonteCH = 0.;
    for (int valveIndex = 0; valveIndex < valveCount; valveIndex++) {
        const int gasValveCell = state.posicVGLG[valveIndex];
        CelG &valveCell = state.celulaG[gasValveCell];
        const Cel &productionCell = state.celula[state.posicVGLP[valveIndex]];
        // Behind the interface the valve discharges completion fluid, ahead of it gas.
        valveCell.massfonteCH =
            gasValveCell >= state.celInter && valveCell.razInter < kMidCellInterfaceRatio
                ? primeValveMassSource<kCompletionFluidThroughValve>(state, valveIndex, valveCell, productionCell)
                : primeValveMassSource<kGasThroughValve>(state, valveIndex, valveCell, productionCell);
    }
    updateMaster2Source(state);
}

void updateMaster2Source(const GasLiftState &state) {
    const int posicM2 = state.arq.master2.posic;
    CelG &upstreamCell = state.celulaG[posicM2];
    CelG &downstreamCell = state.celulaG[posicM2 + 1];
    ChokeGas &choke = upstreamCell.chkcell;
    const double areamenor = std::min(upstreamCell.duto.area, upstreamCell.dutoR.area);
    const bool throttling = choke.areagarg <= kMaster2ThrottlingAreaFraction * areamenor &&
                            choke.areagarg >= kMaster2ClosedAreaFraction * areamenor;
    if (!throttling) {
        upstreamCell.fonteM2 = 0.;
        downstreamCell.fonteM2 = 0.;
        return;
    }
    const double rhoM = upstreamCell.flui.MasEspGas(upstreamCell.pres, upstreamCell.temp);
    const double rhoJ = downstreamCell.flui.MasEspGas(downstreamCell.pres, downstreamCell.temp);
    const double hidroM =
        -0.5 * rhoM * upstreamCell.dx0 * sin(upstreamCell.duto.teta) * 9.80665 / 98066.52;
    const double hidroJ =
        0.5 * rhoJ * downstreamCell.dx0 * sin(downstreamCell.duto.teta) * 9.80665 / 98066.52;
    if (downstreamCell.pres < upstreamCell.pres) {
        choke.presEstag = upstreamCell.pres + hidroM;
        choke.presGarg = downstreamCell.pres + hidroJ;
        choke.tempEstag = upstreamCell.temp;
        upstreamCell.fonteM2 = -choke.massica();
    } else {
        choke.presEstag = downstreamCell.pres;
        choke.presGarg = upstreamCell.pres;
        choke.tempEstag = downstreamCell.temp;
        upstreamCell.fonteM2 = choke.massica();
    }
    downstreamCell.fonteM2 = -upstreamCell.fonteM2;
}

void advanceGasSubStep(const GasLiftState &state, const thermal::ThermalState &dependencies) {
    for (int gasCellIndex = 0; gasCellIndex <= state.ncelGas; gasCellIndex++)
        state.celulaG[gasCellIndex].DeVoltaParaoFuturo();
    state.dtInter = state.dt;
    if (state.arq.descarga == 1) {
        state.celInterIni = state.celInter;
        state.dtInterIni = state.dtInter;
        state.velInterIni = state.velInter;
        advanceInterface(state);
    }
    if (state.dtInter < state.dt) {
        state.dt = state.dtInter;
        for (int cellIndex = 0; cellIndex <= state.ncel; cellIndex++) {
            Cel &cell = state.celula[cellIndex];
            cell.dt = state.dt;
            cell.dt2 = state.dt;
            cell.dtPig = state.dt;
        }
    }

    for (int gasCellIndex = 0; gasCellIndex <= state.ncelGas; gasCellIndex++) {
        CelG &cell = state.celulaG[gasCellIndex];
        cell.dt = state.dt;
        cell.dTdt = 0;
    }

    // The temperature and density updates below stop before this cell: past the last one without an interface, at
    // the interface cell's left neighbour otherwise.
    const int gasLoopEnd = state.celInter <= state.ncelGas ? state.celInter - 1 : state.ncelGas + 1;

    const int maximumThermalCouplingCycles = state.arq.cicloAcopTerm;
    for (int thermalCouplingCycle = 0; thermalCouplingCycle <= maximumThermalCouplingCycles; thermalCouplingCycle++) {
        assembleAndSolveGasSystem(state);
        updateGasLine(state);
        updateGasTemperatures(state, dependencies, gasLoopEnd);
        if (thermalCouplingCycle < maximumThermalCouplingCycles)
            for (int renewedCellIndex = 0; renewedCellIndex <= state.ncelGas; renewedCellIndex++)
                state.celulaG[renewedCellIndex].FeiticoDoTempo();
    }

    updateGasDensities(state, gasLoopEnd);

    for (int gasCellIndex = 0; gasCellIndex <= state.ncelGas; gasCellIndex++)
        state.celulaG[gasCellIndex].presini = state.celulaG[gasCellIndex].pres;

    if (state.arq.descarga == 1)
        solveUnloading(state, dependencies);
}

void assembleAndSolveGasSystem(const GasLiftState &state) {
    const double chokeOpeningFraction = withGasInletCondition(
        state.celulaG[0].tipoCC,
        [&](auto condition) { return injectionChokeOpening(state, condition); });
    CapturaExcecao capturaOmp;
#pragma omp parallel for num_threads(state.vg1dSP->ntrd)
    for (int gasCellIndex = 0; gasCellIndex <= state.ncelGas; gasCellIndex++) {
        try {
            CelG &cell = state.celulaG[gasCellIndex];
            cell.GeraLocal(state.ncelGas, state.presiniG, state.tempiniG, chokeOpeningFraction);
            const int firstRow = kGasLineUnknownsPerCell * gasCellIndex;
            for (int bandIndex = 0; bandIndex < kGasLineStencilCoefficients; bandIndex++) {
                state.gasSystemMatrix[firstRow][bandIndex - kGasLineUnknownsPerCell] = cell.local[0][bandIndex];
                state.gasSystemMatrix[firstRow + 1][bandIndex - kGasLineUnknownsPerCell - 1] = cell.local[1][bandIndex];
                state.gasSystemMatrix[firstRow + 2][bandIndex - kGasLineUnknownsPerCell - 2] = cell.local[2][bandIndex];
            }
            state.gasRightHandSide[firstRow] = cell.TL[0];
            state.gasRightHandSide[firstRow + 1] = cell.TL[1];
            state.gasRightHandSide[firstRow + 2] = cell.TL[2];
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();
    state.gasSystemMatrix.GaussElimPP(state.gasRightHandSide);
}

void updateGasLine(const GasLiftState &state) {
    // The unknowns of a gas cell in the solved system: its pressure, then the gas mass flow through its right face.
    const auto pressureOf = [&](int i) { return state.gasRightHandSide[kGasLineUnknownsPerCell * i]; };
    const auto rightFaceFlowOf = [&](int i) {
        return state.gasRightHandSide[kGasLineUnknownsPerCell * i + 1];
    };
    for (int gasCellIndex = 0; gasCellIndex <= state.ncelGas; gasCellIndex++) {
        CelG &cell = state.celulaG[gasCellIndex];
        // The first cell counts as the first even when it is also the last.
        const bool first = gasCellIndex == 0;
        const bool last = !first && gasCellIndex == state.ncelGas;
        cell.pres = pressureOf(gasCellIndex);
        cell.presL = first ? cell.pres : pressureOf(gasCellIndex - 1);
        cell.presR = last ? cell.pres : pressureOf(gasCellIndex + 1);
        cell.VGasR = rightFaceFlowOf(gasCellIndex);
        if (!first)
            cell.VGasL = rightFaceFlowOf(gasCellIndex - 1);
        if (!last)
            cell.VGasRR = rightFaceFlowOf(gasCellIndex + 1);
    }
}

void updateGasTemperatures(const GasLiftState &state, const thermal::ThermalState &dependencies, int gasLoopEnd) {
    CelG &inletCell = state.celulaG[0];
    CelG &outletCell = state.celulaG[state.ncelGas];
    inletCell.temp = state.tempiniG;
    inletCell.dTdt = (inletCell.temp - inletCell.tempini) / state.dt;
    if (outletCell.VGasR < 0.)
        outletCell.temp = kReverseFlowOutletTemperatureCelsius;
    CapturaExcecao capturaOmp;
#pragma omp parallel for num_threads(state.vg1dSP->ntrd)
    for (int gasCellIndex = 1; gasCellIndex < gasLoopEnd; gasCellIndex++) {
        try {
            CelG &cell = state.celulaG[gasCellIndex];
            thermal::computeGasTemperature(dependencies, gasCellIndex, state.celulaG[gasCellIndex - 1].tempini, 0);
            cell.dTdt = (cell.temp - cell.tempini) / state.dt;
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();
}

void updateGasDensities(const GasLiftState &state, int gasLoopEnd) {
    CapturaExcecao capturaOmp;
#pragma omp parallel for num_threads(state.vg1dSP->ntrd)
    for (int gasCellIndex = 0; gasCellIndex < gasLoopEnd; gasCellIndex++) {
        try {
            CelG &cell = state.celulaG[gasCellIndex];
            cell.rg = cell.flui.MasEspGas(cell.pres, cell.temp);
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();

    for (int gasCellIndex = 0; gasCellIndex < gasLoopEnd; gasCellIndex++) {
        CelG &cell = state.celulaG[gasCellIndex];
        cell.u1L = cell.rg * cell.duto.area;
        // The inlet feeds itself; every other cell is fed by the one upstream.
        cell.u1LL = gasCellIndex == 0 ? cell.u1L : state.celulaG[gasCellIndex - 1].u1L;
        if (gasCellIndex > 0) {
            state.celulaG[gasCellIndex - 1].rgR = cell.rg;
            state.celulaG[gasCellIndex - 1].u1R = cell.u1L;
        }
        if (gasCellIndex == state.ncelGas) {
            cell.u1R = cell.u1L;
            cell.rgR = cell.rg;
        }
    }
}

void connectTubing(const GasLiftState &state) {
    forEachCoupledCellPair(state, [&](int i, int gasCellIndex) {
        Cel &productionCell = state.celula[i];
        CelG &gasCell = state.celulaG[gasCellIndex];
        productionCell.calor.Textern2 = gasCell.calor.Tcamada[0][0];
        productionCell.calor.betext = gasCell.calor.betint;
        const int layerIndex = productionCell.calor.geom.ncamadas - 1;
        const int discretizationIndex = productionCell.calor.ncamada[layerIndex] - 1;
        gasCell.calor.Tint2 = productionCell.calor.Tcamada[layerIndex][discretizationIndex];
        productionCell.calor.colunaDia = gasCell.duto.dia;
        productionCell.calor.geom.b = gasCell.calor.geom.a;

        productionCell.calor.Textern1 = gasCell.temp;
        productionCell.calor.Vextern1 = gasCell.VGasR / gasCell.u1L;
        // Ahead of the interface the annulus carries gas; behind it, completion fluid.
        const double gasPressure = gasCell.pres;
        const double gasTemperature = gasCell.temp;
        FluidProperties fluid;
        if (gasCellIndex < state.celInter) {
            const double specificHeat = gasCell.flui.CalorGas(gasPressure, gasTemperature);
            const double density = gasCell.flui.MasEspGas(gasPressure, gasTemperature);
            fluid = {gasCell.flui.CondGas(gasPressure, gasTemperature), specificHeat, density,
                     gasCell.flui.ViscGas(gasPressure, gasTemperature)};
        } else {
            const double specificHeat = gasCell.CalorLiq(gasPressure, gasTemperature);
            const double density = gasCell.MasEspFlu(gasPressure, gasTemperature);
            fluid = {gasCell.CondLiq(gasPressure, gasTemperature), specificHeat, density,
                     gasCell.VisFlu(gasPressure, gasTemperature)};
        }
        publishExternalFluid(productionCell, fluid);
    });
}

double injectionChokeOpening(const GasLiftState &state, InjectionPressureCondition) {
    const double chokeOpeningFraction = state.chokeInj.areagarg / state.celulaG[0].duto.area;
    if (chokeOpeningFraction < kThrottlingChokeOpening) {
        state.chokeInj.presEstag = state.presiniG;
        state.chokeInj.tempEstag = state.tempiniG;
        state.chokeInj.presGarg = state.celulaG[0].pres;
        state.celulaG[0].massfonteCH = state.chokeInj.massica();
    }
    return chokeOpeningFraction;
}

double injectionChokeOpening(const GasLiftState &, InjectionFlowRateCondition) {
    return 1.;
}

void recordValveState(CelG &gasCell, const ChokeGas &choke) {
    gasCell.pEstag = choke.presEstag;
    gasCell.tEstag = choke.tempEstag;
    gasCell.pGarg = choke.presGarg;
    gasCell.tGarg = choke.tempGarg;
    gasCell.qGarg = choke.qGarg;
    gasCell.areaGarg = choke.areagarg;
}

// The gas line in the steady state.

void initializeTubingConnectionSteady(const GasLiftState &state) {
    forEachCoupledCellPair(state, [&](int i, int gasCellIndex) {
        Cel &productionCell = state.celula[i];
        const CelG &gasCell = state.celulaG[gasCellIndex];
        productionCell.calor.Textern2 = gasCell.calor.Textern2;
        productionCell.calor.colunaDia = gasCell.duto.dia;

        const double productionPressure = productionCell.pres;
        const double externalTemperature = state.arq.celg[gasCellIndex].textern;
        const double gasSpecificHeat = gasCell.flui.CalorGas(productionPressure, externalTemperature);
        const double gasDensity = gasCell.flui.MasEspGas(productionPressure, externalTemperature);
        productionCell.calor.Textern1 = gasCell.calor.Textern1;
        productionCell.calor.Vextern1 = 1.;
        publishExternalFluid(productionCell, {gasCell.flui.CondGas(productionPressure, externalTemperature),
                                              gasSpecificHeat, gasDensity, kInitialAnnulusGasViscosityCentipoise});
    });
}

void connectTubingSteady(const GasLiftState &state) {
    forEachCoupledCellPair(state, [&](int i, int gasCellIndex) {
        Cel &productionCell = state.celula[i];
        const CelG &gasCell = state.celulaG[gasCellIndex];
        productionCell.calor.Textern2 = gasCell.calor.Textern1;
        productionCell.calor.colunaDia = gasCell.duto.dia;

        const double gasPressure = gasCell.pres;
        const double gasTemperature = gasCell.temp;
        const double gasSpecificHeat = gasCell.flui.CalorGas(gasPressure, gasTemperature);
        const double gasDensity = gasCell.flui.MasEspGas(gasPressure, gasTemperature);
        productionCell.calor.Textern1 = gasCell.calor.Textern1;
        productionCell.calor.Vextern1 = gasCell.VGasR / gasCell.u1L;
        publishExternalFluid(productionCell, {gasCell.flui.CondGas(gasPressure, gasTemperature), gasSpecificHeat,
                                              gasDensity, gasCell.flui.ViscGas(gasPressure, gasTemperature)});
    });
}

void updateSteadyGasPressure(const GasLiftState &state, int i) {
    CelG &cell = state.celulaG[i];
    CelG &left = state.celulaG[i - 1];
    const double VGasmedL = left.VGasR;

    // The left neighbour's half, at its pressure and temperature; its friction and hydrostatic gradients are recorded
    // on it.
    double pmed;
    {
        const double dx = 0.5 * cell.dxL;
        const double dia = cell.dutoL.a;
        const double area = boreArea(dia);
        const double si = cell.dutoL.peri;
        const double rhog = left.flui.MasEspGas(left.pres, left.temp);
        const double vel1 = VGasmedL / left.u1L;
        const double visc = left.flui.ViscGas(left.pres, left.temp);
        const double re1 = left.Rey(characteristicDiameter(cell.dutoL.revest, cell.dutoL.a, area, si),
                                         vel1, rhog, visc);
        const double f1 = left.fric(re1, cell.dutoL.rug / dia);
        const double gradfric = left.dPdLFric * 0.5 * f1 * rhog *
                                        (fabs(vel1) * vel1) * si * dx / area;
        const double gradhidro = left.dPdLHidro * kGravity * sin(cell.dutoL.teta) * rhog * dx;
        left.termoFric = gradfric / dx;
        left.termoHidro = gradhidro / dx;
        pmed = left.pres - (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;
    }

    // The cell's own half, from the pressure the left half reaches, with the dynamic pressure of the change of flow
    // area between the two cells.
    {
        const double tmed = left.temp;
        const double dx = 0.5 * cell.dx0;
        const double dia = cell.duto.a;
        const double area = boreArea(dia);
        const double si = cell.duto.peri;
        const double rhog = cell.flui.MasEspGas(pmed, tmed);
        const double leftFlowArea = cell.dutoL.area;
        const double flowArea = cell.duto.area;
        const double VarArea = 1 / (leftFlowArea * leftFlowArea) - 1 / (flowArea * flowArea);
        const double dpDina =
            0.5 * VGasmedL * VGasmedL * VarArea / rhog;
        const double vel1 = VGasmedL / (rhog * area);
        const double visc = cell.flui.ViscGas(pmed, tmed);
        const double re1 = cell.Rey(characteristicDiameter(cell.duto.revest, cell.duto.a, area, si),
                                         vel1, rhog, visc);
        const double f1 = cell.fric(re1, cell.duto.rug / dia);
        const double gradfric = cell.dPdLFric * 0.5 * f1 * rhog *
                                        (fabs(vel1) * vel1) * si * dx / area;
        const double gradhidro = cell.dPdLHidro * kGravity * sin(cell.duto.teta) * rhog * dx;
        cell.pres =
            pmed - (gradfric + gradhidro - dpDina) / units::kPascalPerKgfPerCm2;
    }
    left.presR = cell.pres;
    if (i < state.ncelGas)
        state.celulaG[i + 1].presL = cell.pres;
    cell.presini = cell.pres;
}

void updateSteadyGasTemperature(const GasLiftState &state, int i) {
    if (state.thermalSourceDisabled) {
        CelG &cell = state.celulaG[i];
        cell.temp = cell.calor.Textern1;
        return;
    }
    const bool insideCoupling = i >= state.AnulaColunaIni && i <= state.AnulaColunaFim;
    if (insideCoupling)
        coupledSteadyGasTemperature(state, i);
    else
        marchSteadyGasTemperature(state, i);
}

void marchSteadyGasTemperature(const GasLiftState &state, int cellIndex) {
    CelG &cell = state.celulaG[cellIndex];
    CelG &left = state.celulaG[cellIndex - 1];
    const double dx = cell.dx0;
    const double dxmed = 0.5 * (cell.dx0 + left.dx0);
    const double dTdLMed = (cell.dx0 * cell.dTdLCor + left.dx0 * left.dTdLCor) / (cell.dx0 + left.dx0);
    const double area = cell.duto.area;
    const double gasDensity = left.flui.MasEspGas(left.pres, left.temp);
    const double ugsmed = left.VGasR / left.u1L;
    const double cpg = left.flui.CalorGas(left.pres, left.temp);
    const double jtg = left.flui.JTG(left.pres, left.temp);
    const double hidro = (gasDensity * ugsmed) * area * kGravity * sin(cell.duto.teta);

    publishInternalGas(left, left.temp, ugsmed,
                       {left.flui.CondGas(left.pres, left.temp), cpg, gasDensity,
                        left.flui.ViscGas(left.pres, left.temp)});

    const bool marches = ugsmed > kMinimumMarchGasVelocity &&
                         cell.duto.a / left.duto.a > kMinimumMarchDiameterRatio &&
                         left.duto.a / cell.duto.a > kMinimumMarchDiameterRatio;
    if (marches) {
        double flucal = left.fluxcal;
        const double flucalCol = 0.;

        const double razdx = dx / (dx + left.dx0);
        const double coefdxT = gasDensity * ugsmed * cpg * area;
        const double coefdxP = gasDensity * ugsmed * jtg * area;
        const double dpdx = 2. * (cell.pres - ((1 - razdx) * left.pres + razdx * cell.pres)) *
                                        98600. / dx;

        const double ugsmed0 = left.VGasL / left.u1L;
        const double deljmix =
            (ugsmed - ugsmed0) / dx;

        const double cinetico = state.arq.nCompTotalUnidadesG / dx < kKineticTermMaximumLengthRatio
                                       ? gasDensity * area * ugsmed * ugsmed *
                                             deljmix
                                       : 0.;

        const double fontemassG = 0.;
        const double fontemassL = 0.;

        const double parcenerg1 = dTdLMed *
                                (coefdxP * dpdx - cinetico - hidro +
                                 fontemassL + fontemassG) /
                                coefdxT;
        double parcenerg2 = dTdLMed * (flucal + flucalCol) / coefdxT;
        const double lengthOverResistance = dxmed / left.calor.resGlob;
        int npasso;
        double dxpasso;
        if (lengthOverResistance < kThermalSubstepLength) {
            npasso = 1;
            dxpasso = dxmed;
        } else {
            npasso = static_cast<int>(2 * lengthOverResistance / kThermalSubstepLength + 1);
            dxpasso = dxmed / npasso;
        }
        double temppasso = dxpasso * (left.temp / dxpasso + parcenerg1 + parcenerg2);
        for (int j = 1; j < npasso; j++) {
            publishInternalGas(left, temppasso, ugsmed,
                               {left.flui.CondGas(left.pres, temppasso), cpg, gasDensity,
                                left.flui.ViscGas(left.pres, temppasso)});
            flucal = left.fluxcal;
            parcenerg2 = dTdLMed * (flucal + flucalCol) / coefdxT;
            temppasso = dxpasso * (temppasso / dxpasso + parcenerg1 + parcenerg2);
        }

        cell.temp = temppasso;
    } else {
        cell.temp = cell.calor.Textern1;
    }

    clampAndPropagateTemperature(state, cellIndex);
}

void coupledSteadyGasTemperature(const GasLiftState &state, int i) {
    CelG &cell = state.celulaG[i];
    CelG &left = state.celulaG[i - 1];
    if (state.annulusThermalCoupling) {
        const int iconecte = facingCouplingCell(state, i);
        const int iconecte2 = iconecte == state.ncel ? iconecte - 1 : iconecte;

        const Cel &facingCell = state.celula[iconecte];
        cell.temp = state.celula[iconecte2].calor.resGlob * facingCell.calor.fluxFim + facingCell.temp;

        if (state.arq.correcaoContracorPerm == 1) {
            const double dxmed = 0.5 * (cell.dx0 + left.dx0);
            double cpg = left.flui.CalorGas(left.pres, left.temp);
            double invCap =
                1. / (facingCell.calor.cpint * facingCell.MC) + 1. / (cpg * left.VGasR);
            const double templog = -exp(-(1. / state.celula[iconecte2].calor.resGlob) *
                                         (1 + 0 * facingCell.duto.peri) * dxmed * invCap) *
                                        (state.celula[iconecte2 + 1].temp - left.temp) +
                                    state.celula[iconecte2].temp;

            cell.temp = std::min(cell.temp, templog);
        }
    }

    clampAndPropagateTemperature(state, i);

    const double ugsmed = left.VGasR / left.u1L;
    const double rhog = left.flui.MasEspGas(left.pres, left.temp);
    double cpg = left.flui.CalorGas(left.pres, left.temp);

    publishInternalGas(cell, cell.temp, ugsmed,
                       {left.flui.CondGas(left.pres, left.temp), cpg, rhog,
                        left.flui.ViscGas(left.pres, left.temp)});
}

void computeSteadyGasFlowRate(const GasLiftState &state, const thermal::ThermalState &dependencies, int cellIndex) {
    CelG &cell = state.celulaG[cellIndex];
    const int nvalv = state.arq.nvalvgas;
    bool matched = false;
    for (int j = 0; j < nvalv; j++) {
        if (state.posicVGLG[j] == cellIndex) {
            matched = true;
            Cel &productionCell = state.celula[state.posicVGLP[j]];
            cell.massfonteCH = primeValveMassSource<kGasThroughValve>(state, j, cell, productionCell);
            cell.VGasR = cellIndex > 0 ? state.celulaG[cellIndex - 1].VGasR - cell.massfonteCH : cell.massfonteCH;

            productionCell.acsr.injg.QGas =
                cell.massfonteCH * units::kSecondsPerDay / (kAirDensityAtStandardConditions * cell.flui.Deng);
            productionCell.acsr.injg.temp = injectedGasTemperature(state, dependencies, j, productionCell);
            productionCell.fontemassGR = cell.massfonteCH;

            if (cell.VGasR <= 0. && cellIndex < state.ncelGas) {
                cell.VGasR = 0.;
                for (int j1 = j + 1; j1 < nvalv; j1++) {
                    state.celulaG[state.posicVGLG[j1]].massfonteCH = 0;
                    state.celula[state.posicVGLP[j1]].fontemassGR = 0.;
                }
            }

            state.celulaG[cellIndex - 1].VGasRR = cell.VGasR;
            if (cellIndex < state.ncelGas)
                state.celulaG[cellIndex + 1].VGasL = cell.VGasR;
        }
    }
    if (!matched) {
        CelG &left = state.celulaG[cellIndex - 1];
        cell.VGasR = left.VGasR - 0 * cell.massfonteCH;
        left.VGasRR = cell.VGasR;
        if (cellIndex < state.ncelGas)
            state.celulaG[cellIndex + 1].VGasL = cell.VGasR;
    }
}

void initializeSteadyValveGasFlowRate(const GasLiftState &state, int i) {
    const int valveCount = state.arq.nvalvgas;
    const double tempRev = state.celulaG[0].calor.Textern1;
    for (int valveIndex = 0; valveIndex < valveCount; valveIndex++) {
        const int productionValveCell = state.posicVGLP[valveIndex];
        if (i != productionValveCell)
            continue;
        Cel &productionCell = state.celula[productionValveCell];
        const CelG &valveCell = state.celulaG[state.posicVGLG[valveIndex]];
        // This site reads the flag the other way round from the rest: "1 is the flow
        // rate, anything else the pressure", where every other reads "0 is the
        // pressure, anything else the flow rate". The readings differ only for a
        // value outside {0, 1}, which the input does not reject.
        withGasInletCondition(state.celulaG[0].tipoCC == kGasInletInjectionFlowRate ? kGasInletInjectionFlowRate
                                                                                     : kGasInletInjectionPressure,
                              [&](auto condition) {
                                  setSteadyValveGasMassSource(state, valveIndex, valveCount, tempRev,
                                                              condition);
                              });
        productionCell.acsr.injg.QGas =
            valveCell.massfonteCH * units::kSecondsPerDay /
            valveCell.flui.MasEspGas(kStandardPressureKgfPerCm2, kStandardTemperatureCelsius);
        productionCell.acsr.injg.temp = tempRev;
        productionCell.fontemassGR = valveCell.massfonteCH;
    }
}

double steadyGasPressureDrop(const GasLiftState &state, int i) {
    CelG &cell = state.celulaG[i];
    CelG &left = state.celulaG[i - 1];
    const double VGasmedR = left.VGasR;

    // The cell's own half, at its pressure and temperature.
    double difpres;
    {
        const double dx = 0.5 * cell.dx0;
        const double dia = cell.duto.a;
        const double area = boreArea(dia);
        const double si = cell.duto.peri;
        const double rhog = cell.flui.MasEspGas(cell.pres, cell.temp);
        const double vel1 = VGasmedR / cell.u1L;
        const double visc = cell.flui.ViscGas(cell.pres, cell.temp);
        const double re1 = cell.Rey(characteristicDiameter(cell.duto.revest, cell.duto.a, area, si),
                                         vel1, rhog, visc);
        const double f1 = cell.fric(re1, cell.duto.rug / dia);
        const double gradfric = cell.dPdLFric * (0.5 * f1 * rhog *
                                                         (fabs(vel1) * vel1) * si * dx / area);
        const double gradhidro = cell.dPdLHidro * (kGravity * sin(cell.duto.teta) * rhog * dx);
        difpres = (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;
    }

    // The left neighbour's half, at the pressure the cell's half reaches and the mean temperature of the two cells.
    const double pmed = cell.pres + difpres;
    const double tmed = (cell.dx0 * cell.temp + cell.dxL * cell.tempL) / (cell.dx0 + cell.dxL);
    {
        const double dx = 0.5 * cell.dxL;
        const double dia = cell.dutoL.a;
        const double area = boreArea(dia);
        const double si = cell.dutoL.peri;
        const double rhog = cell.flui.MasEspGas(pmed, tmed);
        const double vel1 = VGasmedR / (rhog * area);
        const double visc = left.flui.ViscGas(pmed, tmed);
        const double re1 = cell.Rey(characteristicDiameter(cell.dutoL.revest, cell.dutoL.a, area, si),
                                         vel1, rhog, visc);
        const double f1 = left.fric(re1, cell.dutoL.rug / dia);
        const double gradfric = left.dPdLFric * (0.5 * f1 * rhog *
                                                         (fabs(vel1) * vel1) * si * dx / area);
        const double gradhidro = left.dPdLHidro * (kGravity * sin(cell.dutoL.teta) * rhog * dx);
        difpres += (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;
    }
    return difpres;
}

double steadyInjectionPressureDrop(const GasLiftState &state, int i) {
    Cel &cell = state.celula[i];
    Cel &left = state.celula[i - 1];

    // The cell's own half, at its auxiliary pressure and the mean temperature of the two cells, with the flow from the
    // left neighbour.
    double difpres;
    double vel1;
    {
        const double dx = 0.5 * cell.dx;
        const double dia = cell.duto.a;
        const double area = boreArea(dia);
        const double si = cell.duto.peri;
        const double tmed = (cell.dx * cell.temp + cell.dxL * left.temp) / (cell.dx + cell.dxL);
        const double rho = cell.fluicol.MasEspFlu(cell.presaux, tmed);
        vel1 = left.QL / area;
        const double visc = cell.fluicol.VisFlu(cell.presaux, tmed);
        const double re1 = cell.Rey(characteristicDiameter(cell.duto.revest, cell.duto.a, area, si),
                                         vel1, rho, visc);
        const double f1 = cell.fric(re1, cell.duto.rug / dia);
        const double gradfric = cell.dPdLFric * 0.5 * f1 * rho *
                                        (fabs(vel1) * vel1) * si * dx / area;
        const double gradhidro = cell.dPdLHidro * kGravity * sin(cell.duto.teta) * rho * dx;
        difpres = (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;
    }

    // The left neighbour's half, at its pressure and temperature, with the flow from the cell before it.
    const double pmed = left.pres;
    {
        const double dx = 0.5 * cell.dxL;
        const double dia = cell.dutoL.a;
        const double area = boreArea(dia);
        const double si = cell.dutoL.peri;
        const double tmed = left.temp;
        const double rho = cell.fluicol.MasEspFlu(pmed, tmed);
        // Cell 1 has no cell before its left neighbour: its left half keeps the velocity of its own half.
        const double leftFluidVelocity = i > 1 ? state.celula[i - 2].QL / area : vel1;
        const double visc = cell.fluicol.VisFlu(pmed, tmed);
        const double re1 = cell.Rey(characteristicDiameter(cell.dutoL.revest, cell.dutoL.a, area, si),
                                         leftFluidVelocity, rho, visc);
        const double f1 = left.fric(re1, cell.dutoL.rug / dia);
        const double gradfric = left.dPdLFric * 0.5 * f1 * rho *
                                        (fabs(leftFluidVelocity) * leftFluidVelocity) * si * dx / area;
        const double gradhidro = left.dPdLHidro * kGravity * sin(cell.dutoL.teta) * rho * dx;
        difpres += (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;
    }
    return difpres;
}

void setSteadyValveGasMassSource(const GasLiftState &state, int valveIndex, int nvalv, double,
                                 InjectionFlowRateCondition) {
    const double vazvalv = (state.arq.gasinj.vazgas[0] *
                            state.celulaG[0].flui.MasEspGas(kStandardPressureKgfPerCm2, kStandardTemperatureCelsius) /
                            units::kSecondsPerDay) /
                           nvalv;
    state.celulaG[state.posicVGLG[valveIndex]].massfonteCH = vazvalv;
}

void setSteadyValveGasMassSource(const GasLiftState &state, int valveIndex, int, double tempRev,
                                 InjectionPressureCondition) {
    const int gasValveCell = state.posicVGLG[valveIndex];
    ChokeGas &choke = state.chokeVGL[valveIndex];
    const Cel &productionCell = state.celula[state.posicVGLP[valveIndex]];
    const double casingPressure = state.celulaG[gasValveCell].pres;
    choke.presEstag = casingPressure;
    choke.presGarg = productionCell.pres;
    choke.tempEstag = tempRev;
    state.celulaG[gasValveCell].massfonteCH = productionCell.pres < casingPressure ? choke.massica() : 0.;
}

void clampAndPropagateTemperature(const GasLiftState &state, int cellIndex) {
    CelG &cell = state.celulaG[cellIndex];
    cell.temp = std::clamp(cell.temp, kMinimumTemperatureCelsius, kMaximumTemperatureCelsius);

    if (cellIndex > 0)
        state.celulaG[cellIndex - 1].tempR = cell.temp;
    if (cellIndex < state.ncelGas)
        state.celulaG[cellIndex + 1].tempL = cell.temp;
}

void publishInternalGas(CelG &cell, double temperature, double velocity, const FluidProperties &gas) {
    cell.calor.Tint = temperature;
    cell.calor.Vint = velocity;
    cell.calor.kint = gas.conductivity;
    cell.calor.cpint = gas.specificHeat;
    cell.calor.rhoint = gas.density;
    cell.calor.viscint = gas.viscosityCentipoise * units::kPascalSecondPerCentipoise;
    cell.fluxcal = cell.calor.transperm();
}

double boreArea(double diameter) {
    return 0.25 * std::numbers::pi * diameter * diameter;
}

// What every phase uses: the gas-lift valves, the column-annulus coupling and the Reynolds diameter.

template <ValveFluids fluids>
double primeValveMassSource(const GasLiftState &state, int valveIndex, const CelG &gasCell, const Cel &productionCell) {
    ChokeGas &choke = state.chokeVGL[valveIndex];
    const double recovery = fluids.recovery == kInjectedGas ? choke.frec : choke.frecliq;
    choke.presEstag = gasCell.pres;
    choke.presGarg = (productionCell.pres - choke.presEstag * recovery) / (1. - recovery);
    choke.tempEstag = gasCell.temp;
    double massSource = 0.;
    if (productionCell.pres < gasCell.pres)
        massSource = fluids.flow == kInjectedGas ? choke.massica()
                                                 : choke.massica(kInjectedCompletionFluid, state.arq.salinDescarga);
    if (choke.tipo == kGasLiftCalibratedValve)
        massSource *= calibratedValveOpening(choke);
    return massSource;
}

double calibratedValveOpening(const ChokeGas &choke) {
    return calibratedValveOpeningFraction(choke.pcalib * 14.223595, choke.tcalib,
                                          (choke.presEstag - 1.033211) * 14.223595,
                                          (choke.presGarg - 1.033211) * 14.223595,
                                          choke.dextern, choke.areagarg, choke.areagarg / choke.areafole,
                                          units::celsiusToFahrenheit(choke.tempEstag));
}

double calibratedValveOpeningFraction(double PCal, double TCal,
                                      double PVO, double PT, double dextern,
                                      double areagarg, double Rvalv, double Temp) {
    double PB80 = PCal * (1 - Rvalv);
    PB80 = (PB80 + 14.6959488) * (80 + 460.67) / (TCal * 1.8 + 491.67) - 14.6959488;
    const double PBT =
        PB80 * (1 + kBellowsPressureChangePerFahrenheit *
                                (Temp - kBellowsReferenceTemperatureFahrenheit));
    const double areafol = areagarg / Rvalv;
    // The spring rate depends only on whether the valve is a large-bore one.
    const double externalDiameterInches = dextern * units::kCentimetrePerMetre / units::kCentimetrePerInch;
    const double BSR =
        (externalDiameterInches > kLargeBoreValveInches ? kLargeBoreSpringRate : kSmallBoreSpringRate) * areafol;
    const double XMVS = ((PVO - PBT) * areafol -
                         (PVO - PT) * areagarg) /
                        BSR;

    const double RP = sqrt(areagarg * 4. / std::numbers::pi) / 2.0;
    const double RB = sqrt(areafol / std::numbers::pi);
    // The seat offset: the distance from the stem axis to where the bellows
    // meets the seat.
    const double seatOffset = sqrt(RB * RB - RP * RP);
    const double APE =
        std::numbers::pi * RP * XMVS * (XMVS + 2.0 * seatOffset) /
        sqrt((XMVS + seatOffset) * (XMVS + seatOffset) + RP * RP);
    return std::min(APE, areagarg) / areagarg;
}

double injectedGasTemperature(const GasLiftState &state, const thermal::ThermalState &dependencies, int valveIndex, const Cel &productionCell) {
    const ChokeGas &choke = state.chokeVGL[valveIndex];
    const double temperature = choke.presEstag > choke.presGarg
                                   ? thermal::computeGasLiftDischargeTemperature(dependencies, valveIndex)
                                   : productionCell.temp;
    return std::max(temperature, kMinimumTemperatureCelsius);
}

template <typename Visit>
void forEachCoupledCellPair(const GasLiftState &state, Visit &&visit) {
    for (int productionCellIndex = state.ColunaAnulaIni; productionCellIndex >= state.ColunaAnulaFim;
         productionCellIndex--)
        visit(productionCellIndex, facingCouplingCell(state, productionCellIndex));
}

int facingCouplingCell(const GasLiftState &state, int cellIndex) {
    return state.ColunaAnulaIni + state.AnulaColunaIni - cellIndex;
}

void publishExternalFluid(Cel &productionCell, const FluidProperties &fluid) {
    productionCell.calor.kextern1 = fluid.conductivity;
    productionCell.calor.cpextern1 = fluid.specificHeat;
    productionCell.calor.rhoextern1 = fluid.density;
    productionCell.calor.viscextern1 = fluid.viscosityCentipoise * units::kPascalSecondPerCentipoise;
}

double characteristicDiameter(int cased, double bore, double area, double perimeter) {
    return cased == 0 ? bore : 4 * area / perimeter;
}

}  // namespace sisprod::gaslift
