#include "SisProdSteadyStateSearch.h"
#include "DriftFluxClosure.h"
#include "SisProdSources.h"
#include "SisProdGasLift.h"
#include "SisProdThermal.h"
#include "SisProdFluidTracking.h"
#include "SisProdSteadyState.h"
#include "SisProdSteadyStateInternal.h"

#include "GradientCorrelations.h"
#include "Leitura.h"
#include "SisProdConstants.h"
#include "celula3.h"
#include "celulaGas.h"
#include "chokegas.h"
#include "SimulationContext.h"
#include "UnitConversions.h"

#include <math.h>
#include <numbers>

namespace sisprod::steady {

namespace {

/// Publishes cell complementary-liquid fraction to face, pig and initial transient values.
void publishSteadyComplementaryFraction(const SteadyStateState &state, int i) {
    if (i < state.ncel) {
        state.celula[i + 1].betL = state.celula[i].bet;
        state.celula[i + 1].betLini = state.celula[i].bet;
        state.celula[i + 1].betLI = state.celula[i].bet;
    }
    state.celula[i].betini = state.celula[i].bet;
    state.celula[i - 1].betR = state.celula[i].bet;
    state.celula[i - 1].betRini = state.celula[i].bet;
    state.celula[i].betPigD = state.celula[i].bet;
    state.celula[i].betPigDini = state.celula[i].bet;
    state.celula[i].betPigE = state.celula[i].bet;
    state.celula[i].betPigEini = state.celula[i].bet;
    state.celula[i].betI = state.celula[i].bet;
    state.celula[i - 1].betRI = state.celula[i].bet;
}

/// Publishes cell void fraction to face, pig and initial transient values.
void publishSteadyVoidFraction(const SteadyStateState &state, int i) {
    state.celula[i].alfini = state.celula[i].alf;
    state.celula[i - 1].alfR = state.celula[i].alf;
    state.celula[i - 1].alfRini = state.celula[i].alf;
    if (i < state.ncel)
        state.celula[i + 1].alfL = state.celula[i].alf;
    if (i < state.ncel)
        state.celula[i + 1].alfLini = state.celula[i].alf;
    state.celula[i].alfPigD = state.celula[i].alf;
    state.celula[i].alfPigDini = state.celula[i].alf;
    state.celula[i].alfPigE = state.celula[i].alf;
    state.celula[i].alfPigEini = state.celula[i].alf;
}

/// Resolves the phase fractions of cell i for the two reverse mass marches.
///
/// Four regimes -- no flow, liquid only, gas only, two-phase -- and the drift
/// closure the two-phase arm needs, shared by advanceReverseSteadyMass and
/// advanceReverseCompositionalSteadyMass.
///
/// After publication, the reverse black-oil march zeroes the complementary-liquid
/// residence time; the reverse compositional march propagates it from the upstream cell.
void applyReverseSteadyPhaseFractions(const SteadyStateState &state, const SteadyDependencies &dependencies, int i, double rhol, double rhog) {
    if (fabs(state.celula[i].QG + state.celula[i].QL) < (*state.vg1dSP).localtiny) {
        if (state.arq.tipoFluido == 1) {
            state.celula[i].alf = 0.;
        } else {
            state.celula[i].alf = 1.;
        }
        publishSteadyVoidFraction(state, i);
        publishSteadyComplementaryFraction(state, i);
    } else if (fabs(state.celula[i].QG) < (*state.vg1dSP).localtiny) { // liquid only:
        state.celula[i].alf = 0.;
        publishSteadyVoidFraction(state, i);
        publishSteadyComplementaryFraction(state, i);
    } else if (fabs(state.celula[i].QL) < (*state.vg1dSP).localtiny * 1e-6) { // gas only:
        state.celula[i].alf = 1.;
        publishSteadyVoidFraction(state, i);
        state.celula[i].c0 = 1.;
        state.celula[i].ud = 0.;
        publishSteadyComplementaryFraction(state, i);
    } else { // two-phase
        double c0 = 1.;
        double ud = 0.;
        if (fabs(state.celula[i].QL) > (*state.vg1dSP).localtiny * 1e-6) {
            if (state.iterperm == 0) { // first estimate, first iteration
                // the no-slip void fraction is used, since the correlation that gives the
                // void fraction depends on the void fraction itself
                if ((fabs(state.celula[i].QG) + fabs(state.celula[i].QL)) > (*state.vg1dSP).localtiny) {
                    state.celula[i].alf = fabs(state.celula[i].QG) /
                                    (fabs(state.celula[i].QG) + fabs(state.celula[i].QL));
                    driftflux::coefficient::steadyState(dependencies.closure, i, c0, ud);
                } else
                    state.celula[i].alf = 0.;
                publishSteadyVoidFraction(state, i);
            }
            if (fabs(rhog) / rhol > 0.9) {
                c0 = 1.;
                ud = 0.;
            }

            // at steady state, the void fraction comes from the slip relations,
            // so this is where Co and Ud are obtained:
            else if (fabs(state.celula[i].QG) > (*state.vg1dSP).localtiny && fabs(state.celula[i].QL) > (*state.vg1dSP).localtiny * 1e-6)
                driftflux::coefficient::steadyState(dependencies.closure, i, c0, ud);
            state.celula[i].c0 = c0;
            state.celula[i].ud = ud;
            double area = state.celula[i].duto.area;
            if (fabs(state.celula[i].QG + state.celula[i].QL) > (*state.vg1dSP).localtiny) {
                // void fraction with slip:
                state.celula[i].alf = state.celula[i].QG / (c0 * (state.celula[i].QG + state.celula[i].QL) + ud * area);
                double alfHomo = state.celula[i].QG / (state.celula[i].QG + state.celula[i].QL);
                if (state.celula[i].alf > 1. - 1e-15 || state.celula[i].alf < 1e-15)
                    state.celula[i].alf = alfHomo;

            } else
                state.celula[i].alf = 0.;
            if (state.celula[i].alf > (1 - (*state.vg1dSP).localtiny))
                state.celula[i].alf = state.celula[i].QG / (state.celula[i].QG + state.celula[i].QL);
        } else {
            state.celula[i].alf = 1.;
        }
        if (state.celula[i].alf < 0.)
            state.celula[i].alf = 0.;
        else if (state.celula[i].alf > 1.)
            state.celula[i].alf = 1.;
        // updates the volume fractions of cell i kept in
        // other cells, including the "previous time" values, which do not
        // matter to the steady problem but do if the steady result
        // starts the transient solution:
        publishSteadyVoidFraction(state, i);
        publishSteadyComplementaryFraction(state, i);
    }
}

/// Refreshes the compositional flash of cell i, seeded from the nearest cell
/// upstream or downstream that has a usable calculated beta. Shared by
/// advanceReverseCompositionalSteadyMass and advanceCompositionalSteadyMass.
void refreshCompositionalFlashFromNeighbour(const SteadyStateState &state, int i, double pmed, double tmed) {
    if (((state.iterperm == 0 && i <= 1 && state.searchOrigin == 0) && ((*state.vg1dSP).chaverede == 0 || (*state.vg1dSP).iterRede == 1)) && state.arq.tabelaDinamica == 0) {
        state.celula[i].flui.atualizaPropComp(pmed, tmed, -1, NULL, NULL, state.arq.pocinjec);
    } else if (state.arq.tabelaDinamica == 0) {
        if ((state.iterperm == 0 && state.searchOrigin == 0) && ((*state.vg1dSP).chaverede == 0 || (*state.vg1dSP).iterRede == 1)) {
            int veriI = i - 1;
            while ((state.celula[veriI].flui.dCalculatedBeta > 1 - (0.0 + 1e-15) || state.celula[veriI].flui.dCalculatedBeta < (0.0 + 1e-15)) && (veriI > 0))
                veriI--;
            if ((veriI == 0) && (state.celula[veriI].flui.dCalculatedBeta > 1 - (0.0 + 1e-15) || state.celula[veriI].flui.dCalculatedBeta < (0.0 + 1e-15)))
                state.celula[i].flui.atualizaPropComp(pmed, tmed, -1, NULL, NULL, state.arq.pocinjec);
            else
                state.celula[i].flui.atualizaPropComp(pmed, tmed, state.celula[veriI].flui.dCalculatedBeta, state.celula[veriI].flui.oCalculatedLiqComposition,
                                                state.celula[veriI].flui.oCalculatedVapComposition, state.arq.pocinjec);
        } else {
            int veriI;
            int veriIinf = i;
            while ((state.celula[veriIinf].flui.dCalculatedBeta > 1 - 1e-15 ||
                    state.celula[veriIinf].flui.dCalculatedBeta < 1e-15) &&
                   veriIinf > 0)
                veriIinf--;
            int veriIsup = i;
            while ((state.celula[veriIsup].flui.dCalculatedBeta > 1 - 1e-15 ||
                    state.celula[veriIsup].flui.dCalculatedBeta < 1e-15) &&
                   veriIsup < state.ncel)
                veriIsup++;
            if ((state.celula[veriIinf].flui.dCalculatedBeta > 1 - 1e-15 ||
                 state.celula[veriIinf].flui.dCalculatedBeta < 1e-15) &&
                (state.celula[veriIsup].flui.dCalculatedBeta < 1. &&
                 state.celula[veriIsup].flui.dCalculatedBeta > 0.))
                veriI = veriIsup;
            else if ((state.celula[veriIsup].flui.dCalculatedBeta > 1 - 1e-15 || state.celula[veriIsup].flui.dCalculatedBeta < 1e-15) &&
                     (state.celula[veriIinf].flui.dCalculatedBeta < 1. && state.celula[veriIinf].flui.dCalculatedBeta > 0.))
                veriI = veriIinf;
            else if (fabs(i - veriIsup) < fabs(i - veriIinf))
                veriI = veriIsup;
            else
                veriI = veriIinf;
            if ((state.celula[veriI].flui.dCalculatedBeta > 1 - (0.0 + 1e-15) || state.celula[veriI].flui.dCalculatedBeta < (0.0 + 1e-15)))
                state.celula[i].flui.atualizaPropComp(pmed, tmed, -1, NULL, NULL, state.arq.pocinjec);
            else
                state.celula[i].flui.atualizaPropComp(pmed, tmed, state.celula[veriI].flui.dCalculatedBeta, state.celula[veriI].flui.oCalculatedLiqComposition,
                                                state.celula[veriI].flui.oCalculatedVapComposition, state.arq.pocinjec);
        }
    }
}

/// Two-phase branch of the compositional phase-regime chain: one arm of the
/// four-way chain in applyCompositionalPhaseRegime, with no other caller.
void applyCompositionalTwoPhaseRegime(const SteadyStateState &state, const SteadyDependencies &dependencies, int i, double rhol, double rhog) {
    double c0 = 1.;
    double ud = 0.;
    if (fabs(state.celula[i].QL) > (*state.vg1dSP).localtiny * 1e-5) {
        if (state.iterperm == 0) { // first estimate, first iteration
            // the no-slip void fraction is used, since the correlation that gives the
            // void fraction depends on the void fraction itself
            if ((fabs(state.celula[i].QG) + fabs(state.celula[i].QL)) > (*state.vg1dSP).localtiny) {
                if (state.monitConvPerm > 0.01)
                    state.celula[i].alf = fabs(state.celula[i].QG) /
                                    (fabs(state.celula[i].QG) + fabs(state.celula[i].QL));
                driftflux::coefficient::steadyState(dependencies.closure, i, c0, ud);
            } else
                state.celula[i].alf = 0.;
            publishSteadyVoidFraction(state, i);
        }
        if (state.arq.tipoModeloDrift == 1) {
            if (fabs(rhog) / rhol > 0.9) {
                c0 = 1.;
                ud = 0.;
            }
            // at steady state, the void fraction comes from the slip relations,
            // so this is where Co and Ud are obtained:
            else if (fabs(state.celula[i].QG) > (*state.vg1dSP).localtiny * 1e-5 && fabs(state.celula[i].QL) > (*state.vg1dSP).localtiny * 1e-5)
                driftflux::coefficient::steadyState(dependencies.closure, i, c0, ud);
            state.celula[i].c0 = c0;
            state.celula[i].ud = ud;
            double area = state.celula[i].duto.area;
            if (fabs(state.celula[i].QG + state.celula[i].QL) > (*state.vg1dSP).localtiny * 1e-5) {
                // void fraction with slip:
                state.celula[i].alf = state.celula[i].QG / (c0 * (state.celula[i].QG + state.celula[i].QL) + ud * area);
                double alfHomo = state.celula[i].QG / (state.celula[i].QG + state.celula[i].QL);
                if (state.celula[i].alf > 1. - 1e-15 || state.celula[i].alf < 1e-15)
                    state.celula[i].alf = alfHomo;
            } else
                state.celula[i].alf = 0.;
            if (state.celula[i].alf > (1 - (*state.vg1dSP).localtiny) && fabs(state.celula[i].QG + state.celula[i].QL) > (*state.vg1dSP).localtiny * 1e-5)
                state.celula[i].alf = state.celula[i].QG / (state.celula[i].QG + state.celula[i].QL);
            else if (state.celula[i].alf > (1 - (*state.vg1dSP).localtiny))
                state.celula[i].alf = 1.;
        } else {
            state.celula[i].alf = 1.;
        }
    } else {
        double holdup;
        double frictionGrad;
        double gravityGrad;
        double totalGrad;
        double reynolds;
        unsigned char flowType;
        executarCorrelacao(state.celula, i, 0, state.arq.AceleraConvergPerm,
                           state.celula[i - 1].correlacaoMR2,
                           holdup, frictionGrad, gravityGrad, totalGrad,
                           reynolds, flowType);
        if(flowType==1 || flowType==2)state.celula[i].arranjo=0;
        if(flowType==3)state.celula[i].arranjo=1;
        if(flowType==4)state.celula[i].arranjo=2;
        if(flowType==6)state.celula[i].arranjo=-1;
        if(flowType==5)state.celula[i].arranjo=-2;
        state.celula[i].alf = 1. - holdup;
    }
    if (state.celula[i].alf < 0.)
        state.celula[i].alf = 0.;
    else if (state.celula[i].alf > 1.)
        state.celula[i].alf = 1.;
    // updates the volume fractions of cell i kept in
    // other cells, including the "previous time" values, which do not
    // matter to the steady problem but do if the steady result
    // starts the transient solution:
    publishSteadyVoidFraction(state, i);
    publishSteadyComplementaryFraction(state, i);

}

/// Resolves the phase fractions of cell i for the compositional mass march.
///
/// Uses localtiny * 1e-5 for the no-flow and phase-presence thresholds.
void applyCompositionalPhaseRegime(const SteadyStateState &state, const SteadyDependencies &dependencies, int i, double rhol, double rhog) {
    if (fabs(state.celula[i].QG + state.celula[i].QL) < (*state.vg1dSP).localtiny * 1e-5) {
        // With no flow, the void fraction carries over from the previous cell.
        state.celula[i].alf = state.celula[i - 1].alf;
        publishSteadyVoidFraction(state, i);
        publishSteadyComplementaryFraction(state, i);
    } else if (fabs(state.celula[i].QG) < (*state.vg1dSP).localtiny * 1e-5) { // liquid only:
        state.celula[i].alf = 0.;
        publishSteadyVoidFraction(state, i);
        publishSteadyComplementaryFraction(state, i);
    } else if (fabs(state.celula[i].QL) < (*state.vg1dSP).localtiny * 1e-5) { // gas only:
        state.celula[i].alf = 1.;
        publishSteadyVoidFraction(state, i);
        state.celula[i].c0 = 1.;
        state.celula[i].ud = 0.;
        publishSteadyComplementaryFraction(state, i);
    } else { // two-phase
        applyCompositionalTwoPhaseRegime(state, dependencies, i, rhol, rhog);
    }
}

/// Source quality and residence time used by compositional mixing and transport.
struct SteadySource {
    double tit;
    double residenceTime;
};

/// Reads the accessory fluid, quality and residence time for compositional mixing.
void readCompositionalSourceProperties(const SteadyStateState &state, int i, ProFlu &fluF, SteadySource &source) {
    double boF = 1.;
    double baF = 1.;
    double fwF = 1.;
    double rhoOF;
    double rhoWF = 1000.;
    if (state.celula[i - 1].acsr.tipo == kAccessoryGasInjection) {
        if (i > 0 && (state.celula[i - 1].flui.dCalculatedBeta > 0. && state.celula[i - 1].flui.dCalculatedBeta < 1.))
            state.celula[i - 1].acsr.injg.FluidoPro.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, state.celula[i - 1].flui.dCalculatedBeta,
                                                               state.celula[i - 1].flui.oCalculatedLiqComposition, state.celula[i - 1].flui.oCalculatedVapComposition, state.arq.pocinjec);
        else
            state.celula[i - 1].acsr.injg.FluidoPro.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, -1, NULL, NULL, state.arq.pocinjec);
        fluF = state.celula[i - 1].acsr.injg.FluidoPro;
        fwF = 0.;
        source.tit = 1.;
        source.residenceTime = state.celula[i - 1].acsr.injg.fluidocol.TR;
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryLiquidInjection) {
        if (i > 0 && (state.celula[i - 1].flui.dCalculatedBeta > 0. && state.celula[i - 1].flui.dCalculatedBeta < 1.))
            state.celula[i - 1].acsr.injl.FluidoPro.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, state.celula[i - 1].flui.dCalculatedBeta,
                                                               state.celula[i - 1].flui.oCalculatedLiqComposition, state.celula[i - 1].flui.oCalculatedVapComposition, state.arq.pocinjec);
        else
            state.celula[i - 1].acsr.injl.FluidoPro.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, -1, NULL, NULL, state.arq.pocinjec);
        fluF = state.celula[i - 1].acsr.injl.FluidoPro;
        boF = fluF.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        baF = fluF.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwF = fluF.BSW * baF / (boF + baF * fluF.BSW - fluF.BSW * boF);
        rhoOF = fluF.MasEspoleo(state.celula[i - 1].pres, state.celula[i - 1].temp);
        rhoWF = fluF.MasEspAgua(state.celula[i - 1].pres, state.celula[i - 1].temp);
        source.tit = (1 - fwF) * rhoOF / ((1 - fwF) * rhoOF + fwF * rhoWF);
        source.residenceTime = state.celula[i - 1].acsr.injl.fluidocol.TR;
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryInflowPerformance) {
        if (i > 0 && (state.celula[i - 1].flui.dCalculatedBeta > 0. && state.celula[i - 1].flui.dCalculatedBeta < 1.))
            state.celula[i - 1].acsr.ipr.FluidoPro.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, state.celula[i - 1].flui.dCalculatedBeta,
                                                              state.celula[i - 1].flui.oCalculatedLiqComposition, state.celula[i - 1].flui.oCalculatedVapComposition, state.arq.pocinjec);
        else
            state.celula[i - 1].acsr.ipr.FluidoPro.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, -1, NULL, NULL, state.arq.pocinjec);
        fluF = state.celula[i - 1].acsr.ipr.FluidoPro;
        boF = fluF.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        baF = fluF.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwF = fluF.BSW * baF / (boF + baF * fluF.BSW - fluF.BSW * boF);
        rhoOF = fluF.MasEspoleo(state.celula[i - 1].pres, state.celula[i - 1].temp);
        rhoWF = fluF.MasEspAgua(state.celula[i - 1].pres, state.celula[i - 1].temp);
        source.tit = (1 - fwF) * rhoOF / ((1 - fwF) * rhoOF + fwF * rhoWF);
        source.residenceTime = 0.;
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryMultipleSource) {
        if (i > 0 && (state.celula[i - 1].flui.dCalculatedBeta > 0. && state.celula[i - 1].flui.dCalculatedBeta < 1.))
            state.celula[i - 1].acsr.injm.FluidoPro.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, state.celula[i - 1].flui.dCalculatedBeta,
                                                               state.celula[i - 1].flui.oCalculatedLiqComposition, state.celula[i - 1].flui.oCalculatedVapComposition, state.arq.pocinjec);
        else
            state.celula[i - 1].acsr.injm.FluidoPro.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, -1, NULL, NULL, state.arq.pocinjec);
        fluF = state.celula[i - 1].acsr.injm.FluidoPro;
        boF = fluF.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        baF = fluF.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwF = fluF.BSW * baF / (boF + baF * fluF.BSW - fluF.BSW * boF);
        rhoOF = fluF.MasEspoleo(state.celula[i - 1].pres, state.celula[i - 1].temp);
        rhoWF = fluF.MasEspAgua(state.celula[i - 1].pres, state.celula[i - 1].temp);
        source.tit = (1 - fwF) * rhoOF / ((1 - fwF) * rhoOF + fwF * rhoWF);
        source.residenceTime = state.celula[i - 1].acsr.injm.fluidocol.TR;
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryLeak && state.celula[i - 1].acsr.fontechk.abertura > 1e-6) {

        if (i > 0 && (state.celula[i - 1].flui.dCalculatedBeta > 0. && state.celula[i - 1].flui.dCalculatedBeta < 1.))
            state.celula[i - 1].acsr.fontechk.fluidoP.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, state.celula[i - 1].flui.dCalculatedBeta,
                                                                 state.celula[i - 1].flui.oCalculatedLiqComposition, state.celula[i - 1].flui.oCalculatedVapComposition, state.arq.pocinjec);
        else
            state.celula[i - 1].acsr.fontechk.fluidoP.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, -1, NULL, NULL, state.arq.pocinjec);
        if (i > 0 && (state.celula[i - 1].flui.dCalculatedBeta > 0. && state.celula[i - 1].flui.dCalculatedBeta < 1.))
            state.celula[i - 1].acsr.fontechk.fluidoPamb.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, state.celula[i - 1].flui.dCalculatedBeta,
                                                                    state.celula[i - 1].flui.oCalculatedLiqComposition, state.celula[i - 1].flui.oCalculatedVapComposition, state.arq.pocinjec);
        else
            state.celula[i - 1].acsr.fontechk.fluidoPamb.atualizaPropComp(state.celula[i - 1].pres, state.celula[i - 1].temp, -1, NULL, NULL, state.arq.pocinjec);
        if (state.celula[i - 1].acsr.fontechk.presT > state.celula[i - 1].acsr.fontechk.pamb) {
            fluF = state.celula[i - 1].acsr.fontechk.fluidoP;
        } else {
            fluF = state.celula[i - 1].acsr.fontechk.fluidoPamb;
        }
        boF = fluF.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        baF = fluF.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwF = fluF.BSW * baF / (boF + baF * fluF.BSW - fluF.BSW * boF);
        rhoOF = fluF.MasEspoleo(state.celula[i - 1].pres, state.celula[i - 1].temp);
        rhoWF = fluF.MasEspAgua(state.celula[i - 1].pres, state.celula[i - 1].temp);
        source.tit = (1 - fwF) * rhoOF / ((1 - fwF) * rhoOF + fwF * rhoWF);
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryRadialPorous) {
        double tRes = state.celula[i - 1].acsr.radialPoro.tRes;
        if (i > 0 && (state.celula[i - 1].flui.dCalculatedBeta > 0. && state.celula[i - 1].flui.dCalculatedBeta < 1.))
            state.celula[i - 1].acsr.radialPoro.flup.atualizaPropComp(state.celula[i - 1].pres, tRes,
                                                                state.celula[i - 1].flui.dCalculatedBeta,
                                                                state.celula[i - 1].flui.oCalculatedLiqComposition, state.celula[i - 1].flui.oCalculatedVapComposition, state.arq.pocinjec);
        else
            state.celula[i - 1].acsr.radialPoro.flup.atualizaPropComp(state.celula[i - 1].pres, tRes, -1, NULL, NULL, state.arq.pocinjec);
        fluF = state.celula[i - 1].acsr.radialPoro.flup;
        boF = fluF.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        baF = fluF.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwF = fluF.BSW * baF / (boF + baF * fluF.BSW - fluF.BSW * boF);
        rhoOF = fluF.MasEspoleo(state.celula[i - 1].pres, state.celula[i - 1].temp);
        rhoWF = fluF.MasEspAgua(state.celula[i - 1].pres, state.celula[i - 1].temp);
        source.tit = (1 - fwF) * rhoOF / ((1 - fwF) * rhoOF + fwF * rhoWF);
        source.residenceTime = 0.;
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryPorous2D) {
        double tRes = state.celula[i - 1].acsr.poroso2D.dados.transfer.tRes;
        if (i > 0 && (state.celula[i - 1].flui.dCalculatedBeta > 0. && state.celula[i - 1].flui.dCalculatedBeta < 1.))
            state.celula[i - 1].acsr.poroso2D.dados.flup.atualizaPropComp(state.celula[i - 1].pres, tRes,
                                                                    state.celula[i - 1].flui.dCalculatedBeta,
                                                                    state.celula[i - 1].flui.oCalculatedLiqComposition, state.celula[i - 1].flui.oCalculatedVapComposition, state.arq.pocinjec);
        else
            state.celula[i - 1].acsr.poroso2D.dados.flup.atualizaPropComp(state.celula[i - 1].pres, tRes, -1, NULL, NULL, state.arq.pocinjec);
        fluF = state.celula[i - 1].acsr.poroso2D.dados.flup;
        boF = fluF.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        baF = fluF.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwF = fluF.BSW * baF / (boF + baF * fluF.BSW - fluF.BSW * boF);
        rhoOF = fluF.MasEspoleo(state.celula[i - 1].pres, state.celula[i - 1].temp);
        rhoWF = fluF.MasEspAgua(state.celula[i - 1].pres, state.celula[i - 1].temp);
        source.tit = (1 - fwF) * rhoOF / ((1 - fwF) * rhoOF + fwF * rhoWF);
        source.residenceTime = 0.;
    }
}

/// Cell i's left face in the compositional steady-state mass step: the upstream
/// cell's properties there, the mass flow rates that cross it (vazMas*) and that
/// its source adds (fonteMas*), and the complementary and hydrocarbon mass flow
/// rates.
struct SteadyFace {
    double tmed;
    double titV;
    double solutionGasRatio;
    double waterVolumeFactor;
    double oilVolumeFactor;
    double vazMasLiq;
    double vazMasGas;
    double fonteMasLiq;
    double fonteMasGas;
    double mComp;
    double mHidro;
};

/// Cell i-1 holds a source: the stream it passes to cell i mixes its own flow
/// with the source's, weighted by the standard oil and water rates before and
/// from the source, and the complementary-liquid fraction is re-evaluated.
void mixUpstreamSourceIntoCell(const SteadyStateState &state, SteadyFace &left, const SteadySource &source, int i, double tH, double tL, ProFlu &fluF) {
    double fwV = state.celula[i - 1].FW;
    double rhoOV = state.celula[i - 1].flui.MasEspoleo(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhoWV = state.celula[i - 1].flui.MasEspAgua(state.celula[i - 1].pres, state.celula[i - 1].temp);
    left.titV = (1 - fwV) * rhoOV / ((1 - fwV) * rhoOV + fwV * rhoWV);
    left.vazMasLiq *= left.titV;
    left.fonteMasLiq *= source.tit;
    if (state.arq.tabelaDinamica == 0) {
        double pesoMolV = 0;
        double pesoMolF = 0;
        for (int j = 0; j < state.celula[i].flui.npseudo; j++) {
            pesoMolV += state.celula[i - 1].flui.masMol[j] * state.celula[i - 1].flui.fracMol[j];
            pesoMolF += fluF.masMol[j] * fluF.fracMol[j];
        }
        double vazMolV = (left.vazMasLiq + left.vazMasGas) / pesoMolV;
        double vazMolF = (left.fonteMasLiq + left.fonteMasGas) / pesoMolF;
        double razMolV = 1.;
        if (fabs(vazMolV + vazMolF) > 1e-15)
            razMolV = vazMolV / (vazMolV + vazMolF);
        if (vazMolF > 0.) {
            for (int j = 0; j < state.celula[i].flui.npseudo; j++) {
                state.celula[i].flui.fracMol[j] = razMolV * state.celula[i - 1].flui.fracMol[j] +
                                            (1. - razMolV) * fluF.fracMol[j];
            }
        } else {
            for (int j = 0; j < state.celula[i].flui.npseudo; j++)
                state.celula[i].flui.fracMol[j] = state.celula[i - 1].flui.fracMol[j];
        }
        state.celula[i].flui.Pmol = 0.;
        for (int j = 0; j < state.celula[i].flui.npseudo; j++)
            state.celula[i].flui.Pmol += state.celula[i].flui.fracMol[j] * state.celula[i].flui.masMol[j];

        state.celula[i].flui.atualizaPropCompStandard();
    }

    double rholis = state.celula[i - 1].flui.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rholisF;
    double boinjl;
    double bainjl;
    double fwinjl;
    if (fabs(left.fonteMasLiq + left.fonteMasGas) > 1e-15) {
        rholisF = fluF.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        boinjl = fluF.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        bainjl = fluF.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwinjl = fluF.BSW * bainjl / (boinjl + bainjl * fluF.BSW - fluF.BSW * boinjl);
    } else {
        rholisF = rholis;
        boinjl = left.oilVolumeFactor;
        bainjl = left.waterVolumeFactor;
        fwinjl = state.celula[i - 1].FW;
    }
    // standard oil flow rate before the source:
    double qostd1;
    if (state.celula[i - 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd1 = state.celula[i - 1].Mliqini * (1. - state.celula[i - 1].FW) * (1. - state.celula[i - 1].bet) / (left.oilVolumeFactor * rholis);
    else
        qostd1 = 0.;

    // standard oil flow rate of the source:
    double qostd2;
    if (fluF.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd2 = state.celula[i - 1].fontemassLR * (1. - fwinjl) / (boinjl * rholisF);
    else
        qostd2 = 0.;

    double hol = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // volume of light components in cell i, following the equations in the report;
    // irrelevant to the steady state, but it must be computed,
    // as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * left.solutionGasRatio / left.oilVolumeFactor);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;
    if (state.arq.trackRGO == -1) {
        // Accounts for dissolved gas in the gas-oil ratio.
        if (hol > (*state.vg1dSP).localtiny && bet < (1. - (*state.vg1dSP).localtiny) && bsw < (1. - (*state.vg1dSP).localtiny))
            state.celula[i].flui.RGO = state.celula[i - 1].VolLeveST * left.oilVolumeFactor / (hol * (1 - bet) * (1 - bsw));
        if (state.celula[i].flui.RGO > (*state.vg1dSP).RGOMax && state.celula[i].flui.RGO < 1e6)
            state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
    }

    double qw1;
    if ((1. - state.celula[i - 1].flui.BSW) > 0)
        qw1 = qostd1 * state.celula[i - 1].flui.BSW / (1. - state.celula[i - 1].flui.BSW);
    else
        qw1 = state.celula[i - 1].Mliqini * state.celula[i - 1].FW * (1. - state.celula[i - 1].bet) / (1000. * state.celula[i - 1].flui.Denag);
    double qw2;
    if ((1. - fluF.BSW) > 0)
        qw2 = qostd2 * fluF.BSW / (1. - fluF.BSW);
    else
        qw2 = state.celula[i - 1].fontemassLR * fwinjl / (1000. * fluF.Denag);

    if (fabs(qw1 + qw2 + qostd1 + qostd2) > 1e-15 && fabs(qw2 + qostd2) > 1e-15 && state.celula[i - 1].fontemassLR > 1e-15)
        state.celula[i].flui.BSW = (qw1 + qw2) / (qw1 + qw2 + qostd1 + qostd2);
    else
        state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW;

    if (fabs(qw1 + qw2) > 1e-15 && state.celula[i - 1].fontemassLR > 1e-15)
        state.celula[i].flui.Denag = (qw1 * state.celula[i - 1].flui.Denag +
                                qw2 * fluF.Denag) /
                               (qw1 + qw2);
    else
        state.celula[i].flui.Denag = state.celula[i - 1].flui.Denag;

    if (fabs(qostd1 + qostd2) > 1e-15 && fabs(qostd2) > 1e-15 && state.celula[i - 1].fontemassLR > 1e-15) { // liquid flow rate > 0
        state.celula[i].flui.TempL = tL;
        state.celula[i].flui.TempH = tH;
        state.celula[i].flui.LVisL = (qostd1 * state.celula[i - 1].flui.VisOM(tL) + qostd2 * fluF.VisOM(tL)) / (qostd1 + qostd2);
        state.celula[i].flui.LVisH = (qostd1 * state.celula[i - 1].flui.VisOM(tH) + qostd2 * fluF.VisOM(tH)) / (qostd1 + qostd2);
    } else {
        state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
        state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
        state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
        state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
    }

    if (state.arq.tipoFluido == 0) {
        // re-evaluates the complementary-liquid volume fraction;
        // note that the liquid source can have a complementary-liquid fraction
        // different from the one at the left of cell i-1
        double boN = state.celula[i].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double baN = state.celula[i].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double fwN = state.celula[i].flui.BSW * baN /
                     (boN + baN * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boN);
        double boI = state.celula[i].flui.BOFunc(state.celula[i].presaux, left.tmed);
        double baI = state.celula[i].flui.BAFunc(state.celula[i].presaux, left.tmed);
        double fwI = state.celula[i].flui.BSW * baI /
                     (boI + baI * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boI);
        double qlpF = state.celula[i - 1].fontemassLR / fluF.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double qlcF = state.celula[i - 1].fontemassCR / state.celula[i].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double betN = (state.celula[i - 1].QL * state.celula[i - 1].bet + qlcF) /
                      (state.celula[i - 1].QL + qlpF + qlcF);
        double qo = (state.celula[i - 1].QL + qlpF + qlcF) * (1 - fwN) * (1 - betN) * boI / left.oilVolumeFactor;
        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny * 1e-5))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet) + qlpF;
        double qc = (state.celula[i - 1].QL * (state.celula[i - 1].bet) + qlcF) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, left.tmed);
        if (fabs(qo + qw + qc) > 1e-15)
            state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
        else
            state.celula[i].bet = state.celula[i - 1].bet;
    } else {
        left.mHidro = state.celula[i].MC - left.mComp;
    }
}

/// Cell i-1 holds no source: the separator gas-oil ratio, BSW, API, gas density
/// and the rest pass unchanged into cell i, and the volume of light components is
/// refreshed, because the transient reads it.
void carryUpstreamCompositionIntoCell(const SteadyStateState &state, SteadyFace &left, int i) {
    // here variables such as the separator GOR, BSW, API, gas density and others do not change; they equal
    // the values of cell i-1
    double liquidHoldup = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // the volume of light components is updated here,
    // following the equations in the report; it is irrelevant to the steady state, but
    // must be computed, as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - liquidHoldup) * rhog / rhogST) + liquidHoldup * (1 - bet) * (1. - bsw) * left.solutionGasRatio / left.oilVolumeFactor);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;

    state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW;

    double fwV = state.celula[i - 1].FW;
    double rhoOV = state.celula[i - 1].flui.MasEspoleo(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhoWV = state.celula[i - 1].flui.MasEspAgua(state.celula[i - 1].pres, state.celula[i - 1].temp);
    left.titV = (1 - fwV) * rhoOV / ((1 - fwV) * rhoOV + fwV * rhoWV);

    for (int j = 0; j < state.celula[i].flui.npseudo; j++)
        state.celula[i].flui.fracMol[j] = state.celula[i - 1].flui.fracMol[j];
    if (i > 1) {
        state.celula[i].flui.iCalculatedStockTankThermodynamicCondition = state.celula[i - 1].flui.iCalculatedStockTankThermodynamicCondition;
        state.celula[i].flui.dStockTankVaporMassFraction = state.celula[i - 1].flui.dStockTankVaporMassFraction;
        state.celula[i].flui.dStockTankLiquidDensity = state.celula[i - 1].flui.dStockTankLiquidDensity;
        state.celula[i].flui.dStockTankVaporDensity = state.celula[i - 1].flui.dStockTankVaporDensity;

        if (state.celula[i].flui.dStockTankLiquidDensity > 0.01) {
            state.celula[i].flui.API = 141.5 / (state.celula[i].flui.dStockTankLiquidDensity / 1000.) - 131.5;
        } else
            state.celula[i].flui.API = 50;
        state.celula[i].flui.Deng = state.celula[i].flui.dStockTankVaporDensity / kAirDensityAtStandardConditions;
        state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;
        state.celula[i].flui.IRGO = state.celula[i - 1].flui.IRGO;
    } else {
        state.celula[i].flui.atualizaPropCompStandard();
    }

    if (state.arq.tipoFluido == 0) { // re-evaluates the complementary-liquid volume fraction;
        // even without a source it can change, because the produced liquid shrinks
        double boI;
        double baI;
        if (state.celula[i].flui.RGO < 1e6)
            boI = state.celula[i].flui.BOFunc(state.celula[i].presaux, left.tmed);
        else
            boI = 1.;
        baI = state.celula[i].flui.BAFunc(state.celula[i].presaux, left.tmed);
        double fwI = state.celula[i].flui.BSW * baI / (boI + baI * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boI);
        double qo = state.celula[i - 1].QL * (1 - state.celula[i - 1].FW) * (1 - state.celula[i - 1].bet) * boI / left.oilVolumeFactor;
        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny * 1e-5))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet);
        double qc;
        qc = state.celula[i - 1].QL * (state.celula[i - 1].bet) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, left.tmed);

        if (fabs(qo + qw + qc) > 1e-15)
            state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
        else
            state.celula[i].bet = state.celula[i - 1].bet;
    } else {
        left.mHidro = state.celula[i].MC - left.mComp;
    }
}

// ------------------------------------------------- mass march helpers ----
//
// Nothing outside advanceSteadyMass calls these fourteen, so they have internal
// linkage rather than a line in the header.
//
// Nine are the arms of the accessory dispatch, one per kind attached to the
// upstream cell. Five close the march once the sources are known, chosen by
// which phases are actually flowing.
void applySteadyMassWithoutSource(const SteadyStateState &state, int i, double bo, double solutionGasRatio, double tmed, double &boI, double &baI, double &fwI) {
    // here variables such as the separator GOR, BSW, API, gas density and others do not change; they equal
    // the values of cell i-1
    double hol = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // the volume of light components is updated here,
    // following the equations in the report; it is irrelevant to the steady state, but
    // must be computed, as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * solutionGasRatio / bo);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;

    if (state.arq.trackRGO == -1) {
        // Accounts for dissolved gas in the gas-oil ratio.
        if (hol > (*state.vg1dSP).localtiny && bet < (1. - (*state.vg1dSP).localtiny) && bsw < (1. - (*state.vg1dSP).localtiny))
            state.celula[i].flui.RGO = state.celula[i - 1].VolLeveST * bo / (hol * (1 - bet) * (1 - bsw));
        if (state.celula[i].flui.RGO > (*state.vg1dSP).RGOMax && state.celula[i].flui.RGO < 1e7)
            state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
    } else
        state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;

    state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW;

    if (state.arq.flashCompleto == 0) { // this switch loads into cell i
        // the variables that matter to the black-oil model
        state.celula[i].flui.Deng = state.celula[i - 1].flui.Deng;
        state.celula[i].flui.yco2 = state.celula[i - 1].flui.yco2;
        if (state.nfluP > 1 || (*state.vg1dSP).chaverede == 1) {
            state.celula[i].flui.API = state.celula[i - 1].flui.API;
            state.celula[i].flui.Denag = state.celula[i - 1].flui.Denag;
            state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
            state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
            state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
            state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
        }
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    }
    if (state.celula[i - 1].bet > (*state.vg1dSP).localtiny * 1e-6) { // re-evaluates the complementary-liquid volume fraction;
        // even without a source it can change, because the produced liquid shrinks
        if (state.celula[i].flui.RGO < 1e6)
            boI = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
        else
            boI = 1.;
        baI = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
        fwI = state.celula[i].flui.BSW * baI / (boI + baI * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boI);
        double qo = state.celula[i - 1].QL * (1 - state.celula[i - 1].FW) * (1 - state.celula[i - 1].bet) * boI / bo;
        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet);
        double qc;
        if (state.celula[i].flui.RGO < 1e7)
            qc = state.celula[i - 1].QL * (state.celula[i - 1].bet) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);
        else
            qc = 0.;

        if ((fabs(qo) + fabs(qw) + fabs(qc)) > 0)
            state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
        else
            state.celula[i].bet = 0.;
    } else
        state.celula[i].bet = state.celula[i - 1].bet;
}

void applySteadyMassDryGasInjection(const SteadyStateState &state, int i, double bo, double rs, double tmed, double &oilVolumeFactorInSitu, double &waterVolumeFactorInSitu, double &fwI) {
    double rholis = state.celula[i - 1].flui.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
    fwI = 0.;
    // standard oil flow rate
    double qostd;
    if (state.celula[i - 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd = state.celula[i - 1].Mliqini * (1. - state.celula[i - 1].FW) * (1. - state.celula[i - 1].bet) / (bo * rholis);
    else
        qostd = 0.;
    // new standard gas flow rate, adding the gas source:
    double qgstd = qostd * state.celula[i - 1].flui.RGO + state.celula[i - 1].acsr.injg.QGas / units::kSecondsPerDay;
    double deng;
    double yco2;
    // balance that sets the gas density and the CO2 fraction from the gas source
    if (fabs(qgstd) > (*state.vg1dSP).localtiny && fabs(state.celula[i - 1].acsr.injg.QGas) > 1e-15) {
        deng = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.Deng + state.celula[i - 1].acsr.injg.QGas * state.celula[i - 1].acsr.injg.FluidoPro.Deng / units::kSecondsPerDay) / qgstd;
        yco2 = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.yco2 + state.celula[i - 1].acsr.injg.QGas * state.celula[i - 1].acsr.injg.FluidoPro.yco2 / units::kSecondsPerDay) / qgstd;
    } else {
        deng = state.celula[i - 1].flui.Deng;
        yco2 = state.celula[i - 1].flui.yco2;
    }

    double hol = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // volume of light components in cell i, following the equations in the report;
    // irrelevant to the steady state, but it must be computed,
    // as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * rs / bo);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;
    if (state.arq.trackRGO == -1) {
        // Accounts for dissolved gas in the gas-oil ratio.
        if (hol > (*state.vg1dSP).localtiny && bet < (1. - (*state.vg1dSP).localtiny) && bsw < (1. - (*state.vg1dSP).localtiny))
            state.celula[i].flui.RGO = state.celula[i - 1].VolLeveST * bo / (hol * (1 - bet) * (1 - bsw));
        if (state.celula[i].flui.RGO > (*state.vg1dSP).RGOMax && state.celula[i].flui.RGO < 1e7)
            state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
    }
    double rgo;
    // new separator GOR, without slip, from the standard gas and oil flow rates
    if (qostd > (*state.vg1dSP).localtiny)
        rgo = qgstd / qostd;
    else
        rgo = state.celula[i - 1].flui.RGO;
    state.celula[i].flui.RGO = rgo;

    state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW; // the BSW does not change with a gas source

    if (state.arq.flashCompleto == 0) { // this switch loads into cell i
        // the variables that matter to the black-oil model
        state.celula[i].flui.Deng = deng;
        state.celula[i].flui.yco2 = yco2;
        if (state.nfluP > 1 || (*state.vg1dSP).chaverede == 1) {
            state.celula[i].flui.API = state.celula[i - 1].flui.API;
            state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
            state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
            state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
            state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
        }
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    }

    if (state.celula[i - 1].bet > (*state.vg1dSP).localtiny * 1e-6 && state.celula[i - 1].alf < 1. - (*state.vg1dSP).localtiny * 1e-6 && fabs(state.celula[i - 1].acsr.injg.QGas) > 1e-15) {
        // re-evaluates the complementary-liquid volume fraction;
        // even without a liquid source it can change,
        // because the produced liquid shrinks
        oilVolumeFactorInSitu = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
        waterVolumeFactorInSitu = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
        fwI = state.celula[i].flui.BSW * waterVolumeFactorInSitu / (oilVolumeFactorInSitu + waterVolumeFactorInSitu * state.celula[i].flui.BSW - state.celula[i].flui.BSW * oilVolumeFactorInSitu);
        double qo = state.celula[i - 1].QL * (1 - state.celula[i - 1].FW) * (1 - state.celula[i - 1].bet) * oilVolumeFactorInSitu / bo;
        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet);
        double qc = state.celula[i - 1].QL * (state.celula[i - 1].bet) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);
        state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
    } else
        state.celula[i].bet = state.celula[i - 1].bet;
}

void applySteadyMassWetGasInjection(const SteadyStateState &state, int i, double tL, double tH, double bo, double ba, double rs, double tmed, double &trF, double &oilVolumeFactorInSitu, double &waterVolumeFactorInSitu, double &fwI) {
    double rholis = state.celula[i - 1].flui.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rholisF;
    double boinjl;
    double bainjl;
    double fwinjl;
    trF = state.celula[i - 1].acsr.injg.fluidocol.TR;
    if (fabs(state.celula[i - 1].acsr.injg.QGas) > 1e-15) {
        rholisF = state.celula[i - 1].acsr.injg.FluidoPro.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        boinjl = state.celula[i - 1].acsr.injg.FluidoPro.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        bainjl = state.celula[i - 1].acsr.injg.FluidoPro.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwinjl = state.celula[i - 1].acsr.injg.FluidoPro.BSW * bainjl / (boinjl + bainjl * state.celula[i - 1].acsr.injg.FluidoPro.BSW - state.celula[i - 1].acsr.injg.FluidoPro.BSW * boinjl);
    } else {
        rholisF = rholis;
        boinjl = bo;
        bainjl = ba;
        fwinjl = state.celula[i - 1].FW;
    }
    // standard oil flow rate
    double qostd = 0.;
    if (state.celula[i - 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd = state.celula[i - 1].Mliqini * (1. - state.celula[i - 1].FW) *
                (1. - state.celula[i - 1].bet) / (bo * rholis);
    // standard oil flow rate of the source:
    double qostd2 = 0.;
    if (state.celula[i - 1].acsr.injg.FluidoPro.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd2 = state.celula[i - 1].fontemassLR * (1. - fwinjl) / (boinjl * rholisF);
    // new standard gas flow rate, adding the gas source:
    double qgstd = qostd * state.celula[i - 1].flui.RGO + state.celula[i - 1].acsr.injg.QGas / units::kSecondsPerDay;
    double deng;
    double yco2;
    // balance that sets the gas density and the CO2 fraction from the gas source
    if (fabs(qgstd) > (*state.vg1dSP).localtiny * 1e-10 && fabs(state.celula[i - 1].acsr.injg.QGas) > 1e-15) {
        deng = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.Deng + state.celula[i - 1].acsr.injg.QGas * state.celula[i - 1].acsr.injg.FluidoPro.Deng / units::kSecondsPerDay) / qgstd;
        yco2 = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.yco2 + state.celula[i - 1].acsr.injg.QGas * state.celula[i - 1].acsr.injg.FluidoPro.yco2 / units::kSecondsPerDay) / qgstd;
    } else {
        deng = state.celula[i - 1].flui.Deng;
        yco2 = state.celula[i - 1].flui.yco2;
    }

    double hol = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // volume of light components in cell i, following the equations in the report;
    // irrelevant to the steady state, but it must be computed,
    // as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * rs / bo);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;
    if (state.arq.trackRGO == -1) {
        // Accounts for dissolved gas in the gas-oil ratio.
        if (hol > (*state.vg1dSP).localtiny && bet < (1. - (*state.vg1dSP).localtiny) && bsw < (1. - (*state.vg1dSP).localtiny))
            state.celula[i].flui.RGO = state.celula[i - 1].VolLeveST * bo / (hol * (1 - bet) * (1 - bsw));
        if (state.celula[i].flui.RGO > (*state.vg1dSP).RGOMax && state.celula[i].flui.RGO < 1e7)
            state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
    }

    // new separator GOR, changed by the liquid source
    if (fabs(qostd + qostd2) > (*state.vg1dSP).localtiny && fabs(state.celula[i - 1].acsr.injg.QGas) > 1e-15)
        state.celula[i].flui.RGO = qgstd / (qostd + qostd2);
    else if (fabs(state.celula[i - 1].acsr.injg.QGas) > 1e-15)
        state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
    else
        state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;

    if (state.nfluP > 1 || (*state.vg1dSP).chaverede == 1) {
        // when the model is ASTM. Note that this only makes sense with more than one
        // production fluid in the JSON, or when the simulation is part of a network
        // with several branches feeding others with fluids of different properties
        // in each branch
        if (fabs(qostd + qostd2) > 1e-15 && state.arq.flashCompleto == 0 && fabs(state.celula[i - 1].acsr.injg.QGas) > 1e-15) {
            double denmixSTD = (141.5 / (131.5 + state.celula[i - 1].flui.API)) * qostd + (141.5 / (131.5 + state.celula[i].flui.API)) * qostd2;
            denmixSTD /= (qostd + qostd2);
            state.celula[i].flui.API = 141.5 / denmixSTD - 131.5;
        } else if (state.arq.flashCompleto == 0)
            state.celula[i].flui.API = state.celula[i - 1].flui.API;
        double qw1;
        if ((1. - state.celula[i - 1].flui.BSW) > 0)
            qw1 = qostd * state.celula[i - 1].flui.BSW / (1. - state.celula[i - 1].flui.BSW);
        else
            qw1 = state.celula[i - 1].Mliqini * state.celula[i - 1].FW * (1. - state.celula[i - 1].bet) / (1000. * state.celula[i - 1].flui.Denag);
        double qw2;
        if ((1. - state.celula[i - 1].acsr.injg.FluidoPro.BSW) > 0)
            qw2 = qostd2 * state.celula[i - 1].acsr.injg.FluidoPro.BSW / (1. - state.celula[i - 1].acsr.injg.FluidoPro.BSW);
        else
            qw2 = state.celula[i - 1].fontemassLR * fwinjl / (1000. * state.celula[i - 1].acsr.injg.FluidoPro.Denag);

        if (fabs(qw1 + qw2 + qostd + qostd2) > 1e-15 && fabs(state.celula[i - 1].acsr.injg.QGas) > 1e-15)
            state.celula[i].flui.BSW = (qw1 + qw2) / (qw1 + qw2 + qostd + qostd2);
        else
            state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW;
        if (fabs(qw1 + qw2) > 1e-15)
            state.celula[i].flui.Denag = (qw1 * state.celula[i - 1].flui.Denag +
                                    qw2 * state.celula[i - 1].acsr.injg.FluidoPro.Denag) /
                                   (qw1 + qw2);
        else
            state.celula[i].flui.Denag = state.celula[i - 1].flui.Denag;
        // re-evaluates the pairs the dead-oil viscosity model needs
        // (ASTM). This is always done with the same maximum and
        // minimum temperatures to build the pairs
        if (fabs(qostd + qostd2) > 1e-15 && state.arq.flashCompleto == 0 && fabs(state.celula[i - 1].acsr.injg.QGas) > 1e-15) { // liquid flow rate > 0
            state.celula[i].flui.TempL = tL;
            state.celula[i].flui.TempH = tH;
            state.celula[i].flui.LVisL = (qostd * state.celula[i - 1].flui.VisOM(tL) + qostd2 * state.celula[i - 1].acsr.injg.FluidoPro.VisOM(tL)) / (qostd + qostd2);
            state.celula[i].flui.LVisH = (qostd * state.celula[i - 1].flui.VisOM(tH) + qostd2 * state.celula[i - 1].acsr.injg.FluidoPro.VisOM(tH)) / (qostd + qostd2);
        } else if (state.arq.flashCompleto == 0 || state.celula[i - 1].acsr.injg.QGas <= 0.) { // without liquid flow
            state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
            state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
            state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
            state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
        }
    }

    if (state.arq.flashCompleto == 0) { // this switch loads into cell i
        // the variables that matter to the black-oil model
        state.celula[i].flui.Deng = deng;
        state.celula[i].flui.yco2 = yco2;
        if (state.nfluP > 1 || (*state.vg1dSP).chaverede == 1) {
            state.celula[i].flui.API = state.celula[i - 1].flui.API;
            state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
            state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
            state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
            state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
        }
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    }

    if (state.celula[i - 1].bet > (*state.vg1dSP).localtiny && state.celula[i - 1].alf < 1. - (*state.vg1dSP).localtiny * 1e-10 && fabs(state.celula[i - 1].acsr.injg.QGas) > 1e-15) {
        // re-evaluates the complementary-liquid volume fraction;
        double boN = state.celula[i].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double baN = state.celula[i].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double fwN = state.celula[i].flui.BSW * baN / (boN + baN * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boN);
        oilVolumeFactorInSitu = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
        waterVolumeFactorInSitu = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
        fwI = state.celula[i].flui.BSW * waterVolumeFactorInSitu / (oilVolumeFactorInSitu + waterVolumeFactorInSitu * state.celula[i].flui.BSW - state.celula[i].flui.BSW * oilVolumeFactorInSitu);
        double qlpF = state.celula[i - 1].fontemassLR / state.celula[i - 1].acsr.injg.FluidoPro.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double qlcF = state.celula[i - 1].fontemassCR / state.celula[i - 1].acsr.injg.fluidocol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp);

        double betN = (state.celula[i - 1].QL * state.celula[i - 1].bet + qlcF) / (state.celula[i - 1].QL + qlpF + qlcF);
        double qo = (state.celula[i - 1].QL + qlpF + qlcF) * (1 - fwN) * (1 - betN) * oilVolumeFactorInSitu / bo;

        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet) + qlpF;

        double qc = (state.celula[i - 1].QL * (state.celula[i - 1].bet) + qlcF) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);

        state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
    } else
        state.celula[i].bet = state.celula[i - 1].bet;
}

void applySteadyMassLiquidInjection(const SteadyStateState &state, int i, double tL, double tH, double bo, double ba, double rs, double tmed, double &trF, double &boI, double &baI, double &fwI) {
    double rholis = state.celula[i - 1].flui.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rholisF;
    double boipr;
    double bainjl;
    double fwinjl;
    trF = state.celula[i - 1].acsr.injl.fluidocol.TR;
    if (fabs(state.celula[i - 1].acsr.injl.QLiq) > 1e-15) {
        rholisF = state.celula[i - 1].acsr.injl.FluidoPro.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        boipr = state.celula[i - 1].acsr.injl.FluidoPro.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        bainjl = state.celula[i - 1].acsr.injl.FluidoPro.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwinjl = state.celula[i - 1].acsr.injl.FluidoPro.BSW * bainjl / (boipr + bainjl * state.celula[i - 1].acsr.injl.FluidoPro.BSW - state.celula[i - 1].acsr.injl.FluidoPro.BSW * boipr);
    } else {
        rholisF = rholis;
        boipr = bo;
        bainjl = ba;
        fwinjl = state.celula[i - 1].FW;
    }
    // standard oil flow rate before the source:
    double qostd = 0.;
    if (state.celula[i - 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd = state.celula[i - 1].Mliqini * (1. - state.celula[i - 1].FW) * (1. - state.celula[i - 1].bet) / (bo * rholis);
    // standard oil flow rate of the source:
    double qostd2 = 0.;
    if (state.celula[i - 1].acsr.injl.FluidoPro.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd2 = state.celula[i - 1].fontemassLR * (1. - fwinjl) / (boipr * rholisF);
    // total gas flow rate at standard conditions: the sum of the gas carried
    // across the left boundary
    // of the cell and the gas associated with the liquid source
    double qgstd = qostd * state.celula[i - 1].flui.RGO + qostd2 * state.celula[i - 1].acsr.injl.FluidoPro.RGO;
    double hol = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // volume of light components in cell i, following the equations in the report;
    // irrelevant to the steady state, but it must be computed,
    // as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * rs / bo);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;

    if (fabs(state.celula[i - 1].acsr.injl.QLiq) > 1e-15) {
        if (state.arq.trackRGO == -1) {
            // Accounts for dissolved gas in the gas-oil ratio.
            if (hol > (*state.vg1dSP).localtiny && bet < (1. - (*state.vg1dSP).localtiny) && bsw < (1. - (*state.vg1dSP).localtiny))
                state.celula[i].flui.RGO = state.celula[i - 1].VolLeveST * bo / (hol * (1 - bet) * (1 - bsw));
            if (state.celula[i].flui.RGO > (*state.vg1dSP).RGOMax)
                state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
        } else {
            // new separator GOR, changed by the liquid source
            if (fabs(qostd + qostd2) > (*state.vg1dSP).localtiny)
                state.celula[i].flui.RGO = qgstd / (qostd + qostd2);
            else
                state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
        }
    } else
        state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;
    // new gas density at standard conditions, changed by the liquid source
    if (fabs(qgstd) > (*state.vg1dSP).localtiny && state.arq.flashCompleto == 0 && fabs(state.celula[i - 1].acsr.injl.QLiq) > 1e-15 &&
        fabs(qgstd) > 1e-15)
        state.celula[i].flui.Deng = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.Deng + qostd2 * state.celula[i - 1].acsr.injl.FluidoPro.RGO * state.celula[i - 1].acsr.injl.FluidoPro.Deng) / qgstd;
    else if (fabs(state.celula[i - 1].acsr.injl.QLiq) <= 1e-15)
        state.celula[i].flui.Deng = state.celula[i - 1].flui.Deng;
    // new CO2 fraction, changed by the liquid source
    if (fabs(qgstd) > (*state.vg1dSP).localtiny && state.arq.flashCompleto == 0 && fabs(state.celula[i - 1].acsr.injl.QLiq) > 1e-15 &&
        fabs(qgstd) > 1e-15)
        state.celula[i].flui.yco2 = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.yco2 + qostd2 * state.celula[i - 1].acsr.injl.FluidoPro.RGO * state.celula[i - 1].acsr.injl.FluidoPro.yco2) / qgstd;
    else if (fabs(state.celula[i - 1].acsr.injl.QLiq) <= 1e-15)
        state.celula[i].flui.yco2 = state.celula[i - 1].flui.yco2;
    if (state.nfluP > 1 || (*state.vg1dSP).chaverede == 1) {
        // when the model is ASTM. Note that this only makes sense with more than one
        // production fluid in the JSON, or when the simulation is part of a network
        // with several branches feeding others with fluids of different properties
        // in each branch
        if (fabs(qostd + qostd2) > 1e-15 && state.arq.flashCompleto == 0 &&
            fabs(state.celula[i - 1].acsr.injl.QLiq) > 1e-15) {
            double denmixSTD = (141.5 / (131.5 + state.celula[i - 1].flui.API)) * qostd +
                               (141.5 / (131.5 + state.celula[i - 1].acsr.injl.FluidoPro.API)) * qostd2;
            denmixSTD /= (qostd + qostd2);
            state.celula[i].flui.API = 141.5 / denmixSTD - 131.5;
        } else if (state.arq.flashCompleto == 0 ||
                   fabs(state.celula[i - 1].acsr.injl.QLiq) <= 1e-15)
            state.celula[i].flui.API = state.celula[i - 1].flui.API;
        double qw1;
        if ((1. - state.celula[i - 1].flui.BSW) > 0)
            qw1 = qostd * state.celula[i - 1].flui.BSW / (1. - state.celula[i - 1].flui.BSW);
        else
            qw1 = state.celula[i - 1].Mliqini * state.celula[i - 1].FW * (1. - state.celula[i - 1].bet) / (1000. * state.celula[i - 1].flui.Denag);
        double qw2;
        if ((1. - state.celula[i - 1].acsr.injl.FluidoPro.BSW) > 0)
            qw2 = qostd2 * state.celula[i - 1].acsr.injl.FluidoPro.BSW / (1. - state.celula[i - 1].acsr.injl.FluidoPro.BSW);
        else
            qw2 = state.celula[i - 1].fontemassLR * fwinjl / (1000. * state.celula[i - 1].acsr.injl.FluidoPro.Denag);

        if (fabs(qw1 + qw2 + qostd + qostd2) > 1e-15 &&
            fabs(state.celula[i - 1].acsr.injl.QLiq) > 1e-15)
            state.celula[i].flui.BSW = (qw1 + qw2) / (qw1 + qw2 + qostd + qostd2);
        else
            state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW;
        if (fabs(qw1 + qw2) > 1e-15)
            state.celula[i].flui.Denag = (qw1 * state.celula[i - 1].flui.Denag +
                                    qw2 * state.celula[i - 1].acsr.injl.FluidoPro.Denag) /
                                   (qw1 + qw2);
        else
            state.celula[i].flui.Denag = state.celula[i - 1].flui.Denag;
        // re-evaluates the pairs the dead-oil viscosity model needs
        // (ASTM). This is always done with the same maximum and
        // minimum temperatures to build the pairs
        if (fabs(qostd + qostd2) > 1e-15 && state.arq.flashCompleto == 0 &&
            fabs(state.celula[i - 1].acsr.injl.QLiq) > 1e-15) { // liquid flow rate > 0
            state.celula[i].flui.TempL = tL;
            state.celula[i].flui.TempH = tH;
            state.celula[i].flui.LVisL = (qostd * state.celula[i - 1].flui.VisOM(tL) + qostd2 * state.celula[i - 1].acsr.injl.FluidoPro.VisOM(tL)) / (qostd + qostd2);
            state.celula[i].flui.LVisH = (qostd * state.celula[i - 1].flui.VisOM(tH) + qostd2 * state.celula[i - 1].acsr.injl.FluidoPro.VisOM(tH)) / (qostd + qostd2);
        } else if (state.arq.flashCompleto == 0) { // without liquid flow
            state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
            state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
            state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
            state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
        }
    }
    if (state.arq.flashCompleto == 0) {
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    }
    if ((state.celula[i - 1].bet > (*state.vg1dSP).localtiny * 1e-6 || fabs(state.celula[i - 1].fontemassCR) > (*state.vg1dSP).localtiny * 1e-6) &&
        fabs(state.celula[i - 1].acsr.injl.QLiq) > 1e-15) {
        // re-evaluates the complementary-liquid volume fraction;
        // note that the liquid source can have a complementary-liquid fraction
        // different from the one at the left of cell i-1
        double boN = state.celula[i].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double baN = state.celula[i].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double fwN = state.celula[i].flui.BSW * baN / (boN + baN * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boN);
        boI = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
        baI = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
        fwI = state.celula[i].flui.BSW * baI / (boI + baI * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boI);
        double qlpF = state.celula[i - 1].fontemassLR / state.celula[i - 1].acsr.injl.FluidoPro.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double qlcF = state.celula[i - 1].fontemassCR / state.celula[i - 1].acsr.injl.fluidocol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double betN = (state.celula[i - 1].QL * state.celula[i - 1].bet + qlcF) / (state.celula[i - 1].QL + qlpF + qlcF);
        double qo = (state.celula[i - 1].QL + qlpF + qlcF) * (1 - fwN) * (1 - betN) * boI / bo;
        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet) + qlpF;
        double qc = (state.celula[i - 1].QL * (state.celula[i - 1].bet) + qlcF) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);
        state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
    } else
        state.celula[i].bet = state.celula[i - 1].bet;
}

void applySteadyMassInflowPerformance(const SteadyStateState &state, int i, double tL, double tH, double bo, double ba, double rs, double tmed, double &trF, double &oilVolumeFactorInSitu, double &waterVolumeFactorInSitu, double &fwI) {
    double rholis = state.celula[i - 1].flui.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rholisF;
    double boipr;
    double baipr;
    double fwipr;
    trF = 0.;
    if (fabs(state.celula[i - 1].fontemassLR) > 1e-15) {
        rholisF = state.celula[i - 1].acsr.ipr.FluidoPro.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        boipr = state.celula[i - 1].acsr.ipr.FluidoPro.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        baipr = state.celula[i - 1].acsr.ipr.FluidoPro.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwipr = state.celula[i - 1].acsr.ipr.FluidoPro.BSW * baipr / (boipr + baipr * state.celula[i - 1].acsr.ipr.FluidoPro.BSW - state.celula[i - 1].acsr.ipr.FluidoPro.BSW * boipr);
    } else {
        rholisF = rholis;
        boipr = bo;
        baipr = ba;
        fwipr = state.celula[i - 1].FW;
    }
    // standard oil flow rate before the source:
    double qostd1 = 0.;
    if (state.celula[i - 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd1 = state.celula[i - 1].Mliqini * (1. - state.celula[i - 1].FW) * (1. - state.celula[i - 1].bet) / (bo * rholis);
    // standard oil flow rate of the source:
    double qostd2 = 0.;
    if (state.celula[i - 1].acsr.ipr.FluidoPro.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd2 = state.celula[i - 1].fontemassLR * (1. - fwipr) / (boipr * rholisF);
    // total gas flow rate at standard conditions: the sum of the gas carried
    // across the left boundary
    // of the cell and the gas associated with the IPR
    double qgstd = qostd1 * state.celula[i - 1].flui.RGO + qostd2 * state.celula[i - 1].acsr.ipr.FluidoPro.RGO;
    double hol = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // volume of light components in cell i, following the equations in the report;
    // irrelevant to the steady state, but it must be computed,
    // as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * rs / bo);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;
    if (state.arq.trackRGO == -1) {
        // Accounts for dissolved gas in the gas-oil ratio.
        if ((state.celula[i - 1].fontemassLR) > 1e-15 && (state.celula[i - 1].fontemassGR) > 1e-15) {
            if (hol > (*state.vg1dSP).localtiny && bet < (1. - (*state.vg1dSP).localtiny) && bsw < (1. - (*state.vg1dSP).localtiny) &&
                fabs(state.celula[i - 1].fontemassLR) > 1e-15)
                state.celula[i].flui.RGO = state.celula[i - 1].VolLeveST * bo / (hol * (1 - bet) * (1 - bsw));
            if (state.celula[i].flui.RGO > (*state.vg1dSP).RGOMax)
                state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
        } else
            state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;

    } else { // new separator GOR, changed by the IPR
        if ((state.celula[i - 1].fontemassLR) > 1e-15 && (state.celula[i - 1].fontemassGR) > 1e-15) {
            if (fabs(qostd1 + qostd2) > (*state.vg1dSP).localtiny * 1e-10)
                state.celula[i].flui.RGO = qgstd / (qostd1 + qostd2);
            else
                state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
        } else
            state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;
    }
    // new gas density at standard conditions, changed by the IPR
    if (state.arq.flashCompleto == 0 && (state.celula[i - 1].fontemassLR) > 1e-15 && (state.celula[i - 1].fontemassGR) > 1e-15 &&
        fabs(qgstd) > 1e-15)
        state.celula[i].flui.Deng = (qostd1 * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.Deng + qostd2 * state.celula[i - 1].acsr.ipr.FluidoPro.RGO * state.celula[i - 1].acsr.ipr.FluidoPro.Deng) / qgstd;
    else
        state.celula[i].flui.Deng = state.celula[i - 1].flui.Deng;
    // new CO2 fraction, changed by the liquid source
    if (state.arq.flashCompleto == 0 && (state.celula[i - 1].fontemassLR) > 1e-15 && (state.celula[i - 1].fontemassGR) > 1e-15 && fabs(qgstd) > 1e-15)
        state.celula[i].flui.yco2 = (qostd1 * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.yco2 + qostd2 * state.celula[i - 1].acsr.ipr.FluidoPro.RGO * state.celula[i - 1].acsr.ipr.FluidoPro.yco2) / qgstd;
    else
        state.celula[i].flui.yco2 = state.celula[i - 1].flui.yco2;
    if (state.nfluP > 1 || (*state.vg1dSP).chaverede == 1) {
        // when the model is ASTM. Note that this only makes sense with more than one
        // production fluid in the JSON, or when the simulation is part of a network
        // with several branches feeding others with fluids of different properties
        // in each branch
        if (fabs(qostd1 + qostd2) > 1e-15 && state.arq.flashCompleto == 0 &&
            (state.celula[i - 1].fontemassLR) > 1e-15) {
            double denmixSTD = (141.5 / (131.5 + state.celula[i - 1].flui.API)) * qostd1 +
                               (141.5 / (131.5 + state.celula[i - 1].acsr.ipr.FluidoPro.API)) * qostd2;
            denmixSTD /= (qostd1 + qostd2);
            state.celula[i].flui.API = 141.5 / denmixSTD - 131.5;
        } else if (state.arq.flashCompleto == 0 || (state.celula[i - 1].fontemassLR) <= 1e-15)
            state.celula[i].flui.API = state.celula[i - 1].flui.API;
        double qw1;
        if ((1. - state.celula[i - 1].flui.BSW) > 0)
            qw1 = qostd1 * state.celula[i - 1].flui.BSW / (1. - state.celula[i - 1].flui.BSW);
        else
            qw1 = state.celula[i - 1].Mliqini * state.celula[i - 1].FW * (1. - state.celula[i - 1].bet) / (1000. * state.celula[i - 1].flui.Denag);
        double qw2;
        if ((1. - state.celula[i - 1].acsr.ipr.FluidoPro.BSW) > 0)
            qw2 = qostd2 * state.celula[i - 1].acsr.ipr.FluidoPro.BSW / (1. - state.celula[i - 1].acsr.ipr.FluidoPro.BSW);
        else
            qw2 = state.celula[i - 1].fontemassLR * fwipr / (1000. * state.celula[i - 1].acsr.ipr.FluidoPro.Denag);

        if (fabs(qw1 + qw2 + qostd1 + qostd2) > 1e-15 &&
            (state.celula[i - 1].fontemassLR) > 1e-15)
            state.celula[i].flui.BSW = ((qw1 + qostd1) * state.celula[i - 1].flui.BSW + (qw2 + qostd2) * state.celula[i - 1].acsr.ipr.FluidoPro.BSW) / (qw1 + qw2 + qostd1 + qostd2);
        else
            state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW;
        if ((qw1 + qw2) > 1e-15)
            state.celula[i].flui.Denag = (qw1 * state.celula[i - 1].flui.Denag +
                                    qw2 * state.celula[i - 1].acsr.ipr.FluidoPro.Denag) /
                                   (qw1 + qw2);
        else
            state.celula[i].flui.Denag = state.celula[i - 1].flui.Denag;
        if ((qostd1 + qostd2) > 1e-15 && state.arq.flashCompleto == 0 && (state.celula[i - 1].fontemassLR) > 1e-15) {
            // re-evaluates the pairs the dead-oil viscosity model needs
            // (ASTM). This is always done with the same maximum and
            // minimum temperatures to build the pairs
            state.celula[i].flui.TempL = tL;
            state.celula[i].flui.TempH = tH;
            state.celula[i].flui.LVisL = (qostd1 * state.celula[i - 1].flui.VisOM(tL) + qostd2 * state.celula[i - 1].acsr.ipr.FluidoPro.VisOM(tL)) / (qostd1 + qostd2);
            state.celula[i].flui.LVisH = (qostd1 * state.celula[i - 1].flui.VisOM(tH) + qostd2 * state.celula[i - 1].acsr.ipr.FluidoPro.VisOM(tH)) / (qostd1 + qostd2);
        } else if (state.arq.flashCompleto == 0 || fabs(state.celula[i - 1].fontemassLR) <= 1e-15) { // without liquid flow
            state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
            state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
            state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
            state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
        }
    }
    if (state.arq.flashCompleto == 0) {
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    }
    if (state.celula[i - 1].bet > (*state.vg1dSP).localtiny * 1e-6 && fabs(state.celula[i - 1].fontemassLR) > 1e-15) {
        // re-evaluates the complementary-liquid volume fraction;
        // note that the IPR can have a complementary-liquid fraction
        // different from the one at the left of cell i-1
        double boN = state.celula[i].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double baN = state.celula[i].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double fwN = state.celula[i].flui.BSW * baN / (boN + baN * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boN);
        oilVolumeFactorInSitu = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
        waterVolumeFactorInSitu = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
        fwI = state.celula[i].flui.BSW * waterVolumeFactorInSitu / (oilVolumeFactorInSitu + waterVolumeFactorInSitu * state.celula[i].flui.BSW - state.celula[i].flui.BSW * oilVolumeFactorInSitu);
        double qlpF = state.celula[i - 1].fontemassLR / state.celula[i - 1].acsr.ipr.FluidoPro.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double qlcF = 0.;
        double betN = (state.celula[i - 1].QL * state.celula[i - 1].bet + qlcF) / (state.celula[i - 1].QL + qlpF + qlcF);
        double qo = (state.celula[i - 1].QL + qlpF + qlcF) * (1 - fwN) * (1 - betN) * oilVolumeFactorInSitu / bo;
        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet) + qlpF;
        double qc = (state.celula[i - 1].QL * (state.celula[i - 1].bet) + qlcF) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);
        state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
    } else
        state.celula[i].bet = state.celula[i - 1].bet;
}

void applySteadyMassMultipleSource(const SteadyStateState &state, int i, double tL, double tH, double bo, double ba, double rs, double tmed, double &trF, double &boI, double &baI, double &fwI) {
    double rholis = state.celula[i - 1].flui.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rholisF;
    double boipr;
    double bainjl;
    double fwinjl;
    trF = state.celula[i - 1].acsr.injm.fluidocol.TR;
    if (fabs(state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) > 1e-15) {
        rholisF = state.celula[i - 1].acsr.injm.FluidoPro.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        boipr = state.celula[i - 1].acsr.injm.FluidoPro.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        bainjl = state.celula[i - 1].acsr.injm.FluidoPro.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwinjl = state.celula[i - 1].acsr.injm.FluidoPro.BSW * bainjl / (boipr + bainjl * state.celula[i - 1].acsr.injm.FluidoPro.BSW - state.celula[i - 1].acsr.injm.FluidoPro.BSW * boipr);
    } else {
        rholisF = rholis;
        boipr = bo;
        bainjl = ba;
        fwinjl = state.celula[i - 1].FW;
    }
    // standard oil flow rate before the source:
    double qostd = 0.;
    if (state.celula[i - 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd = state.celula[i - 1].Mliqini * (1. - state.celula[i - 1].FW) * (1. - state.celula[i - 1].bet) / (bo * rholis);
    // standard oil flow rate of the source:
    double qostd2 = 0.;
    if (state.celula[i - 1].acsr.injm.FluidoPro.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd2 = state.celula[i - 1].fontemassLR * (1. - fwinjl) / (boipr * rholisF);
    // total gas flow rate at standard conditions: the sum of the gas carried
    // across the left boundary
    // of the cell and the gas associated with the liquid source
    double qgstd = qostd * state.celula[i - 1].flui.RGO + qostd2 * state.celula[i - 1].acsr.injm.FluidoPro.RGO;
    double hol = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // volume of light components in cell i, following the equations in the report;
    // irrelevant to the steady state, but it must be computed,
    // as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * rs / bo);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;

    if (state.arq.trackRGO == -1) {
        // Accounts for dissolved gas in the gas-oil ratio.
        if ((state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) > 1e-15) {
            if (hol > (*state.vg1dSP).localtiny && bet < (1. - (*state.vg1dSP).localtiny) && bsw < (1. - (*state.vg1dSP).localtiny))
                state.celula[i].flui.RGO = state.celula[i - 1].VolLeveST * bo / (hol * (1 - bet) * (1 - bsw));
            if (state.celula[i].flui.RGO > (*state.vg1dSP).RGOMax)
                state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
        } else
            state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;
    } else {
        // new separator GOR, changed by the liquid source
        if ((state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) > 1e-15) {
            if (fabs(qostd + qostd2) > (*state.vg1dSP).localtiny)
                state.celula[i].flui.RGO = qgstd / (qostd + qostd2);
            else
                state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
        } else
            state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;
    }
    // new gas density at standard conditions, changed by the liquid source
    if (fabs(qgstd) > (*state.vg1dSP).localtiny * 1e-10 && state.arq.flashCompleto == 0 &&
        (state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) > 1e-15)
        state.celula[i].flui.Deng = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.Deng + qostd2 * state.celula[i - 1].acsr.injm.FluidoPro.RGO * state.celula[i - 1].acsr.injm.FluidoPro.Deng) / qgstd;
    else
        state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;
    // new CO2 fraction, changed by the liquid source
    if (fabs(qgstd) > (*state.vg1dSP).localtiny * 1e-10 && state.arq.flashCompleto == 0 &&
        (state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) > 1e-15)
        state.celula[i].flui.yco2 = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.yco2 + qostd2 * state.celula[i - 1].acsr.injm.FluidoPro.RGO * state.celula[i - 1].acsr.injm.FluidoPro.yco2) / qgstd;
    else
        state.celula[i].flui.yco2 = state.celula[i - 1].flui.yco2;
    if (state.nfluP > 1 || (*state.vg1dSP).chaverede == 1) {
        // when the model is ASTM. Note that this only makes sense with more than one
        // production fluid in the JSON, or when the simulation is part of a network
        // with several branches feeding others with fluids of different properties
        // in each branch
        if (fabs(qostd + qostd2) > 1e-15 && state.arq.flashCompleto == 0 &&
            fabs(state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) > 1e-15) {
            double denmixSTD = (141.5 / (131.5 + state.celula[i - 1].flui.API)) * qostd +
                               (141.5 / (131.5 + state.celula[i - 1].acsr.injm.FluidoPro.API)) * qostd2;
            denmixSTD /= (qostd + qostd2);
            state.celula[i].flui.API = 141.5 / denmixSTD - 131.5;
        } else if (state.arq.flashCompleto == 0 ||
                   fabs(state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) <= 1e-15)
            state.celula[i].flui.API = state.celula[i - 1].flui.API;
        double qw1;
        if ((1. - state.celula[i - 1].flui.BSW) > 0)
            qw1 = qostd * state.celula[i - 1].flui.BSW / (1. - state.celula[i - 1].flui.BSW);
        else
            qw1 = state.celula[i - 1].Mliqini * state.celula[i - 1].FW * (1. - state.celula[i - 1].bet) / (1000. * state.celula[i - 1].flui.Denag);
        double qw2;
        if ((1. - state.celula[i - 1].acsr.injm.FluidoPro.BSW) > 0)
            qw2 = qostd2 * state.celula[i - 1].acsr.injm.FluidoPro.BSW / (1. - state.celula[i - 1].acsr.injm.FluidoPro.BSW);
        else
            qw2 = state.celula[i - 1].fontemassLR * fwinjl / (1000. * state.celula[i - 1].acsr.injm.FluidoPro.Denag);

        if (fabs(qw1 + qw2 + qostd + qostd2) > 1e-15 &&
            (state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) > 1e-15)
            state.celula[i].flui.BSW = (qw1 + qw2) / (qw1 + qw2 + qostd + qostd2);
        else
            state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW;
        if (fabs(qw1 + qw2) > 1e-15 &&
            (state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) > 1e-15)
            state.celula[i].flui.Denag = (qw1 * state.celula[i - 1].flui.Denag +
                                    qw2 * state.celula[i - 1].acsr.injm.FluidoPro.Denag) /
                                   (qw1 + qw2);
        else
            state.celula[i].flui.Denag = state.celula[i - 1].flui.Denag;
        // re-evaluates the pairs the dead-oil viscosity model needs
        // (ASTM). This is always done with the same maximum and
        // minimum temperatures to build the pairs
        if (fabs(qostd + qostd2) > 1e-15 && state.arq.flashCompleto == 0 &&
            (state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) > 1e-15) { // liquid flow rate > 0
            state.celula[i].flui.TempL = tL;
            state.celula[i].flui.TempH = tH;
            state.celula[i].flui.LVisL = (qostd * state.celula[i - 1].flui.VisOM(tL) + qostd2 * state.celula[i - 1].acsr.injm.FluidoPro.VisOM(tL)) / (qostd + qostd2);
            state.celula[i].flui.LVisH = (qostd * state.celula[i - 1].flui.VisOM(tH) + qostd2 * state.celula[i - 1].acsr.injm.FluidoPro.VisOM(tH)) / (qostd + qostd2);
        } else if (state.arq.flashCompleto == 0 ||
                   fabs(state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP) <= 1e-15) { // without liquid flow
            state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
            state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
            state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
            state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
        }
    }
    if (state.arq.flashCompleto == 0) {
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    }
    if ((state.celula[i - 1].bet > (*state.vg1dSP).localtiny * 1e-6 || fabs(state.celula[i - 1].fontemassCR) > (*state.vg1dSP).localtiny) &&
        fabs(state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP + state.celula[i - 1].acsr.injm.MassC) > 1e-15) {
        // re-evaluates the complementary-liquid volume fraction;
        // note that the liquid source can have a complementary-liquid fraction
        // different from the one at the left of cell i-1
        double boN = state.celula[i].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double baN = state.celula[i].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double fwN = state.celula[i].flui.BSW * baN / (boN + baN * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boN);
        boI = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
        baI = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
        fwI = state.celula[i].flui.BSW * baI / (boI + baI * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boI);
        double qlpF = state.celula[i - 1].fontemassLR / state.celula[i - 1].acsr.injm.FluidoPro.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double qlcF = state.celula[i - 1].fontemassCR / state.celula[i - 1].acsr.injm.fluidocol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double betN = (state.celula[i - 1].QL * state.celula[i - 1].bet + qlcF) / (state.celula[i - 1].QL + qlpF + qlcF);
        double qo = (state.celula[i - 1].QL + qlpF + qlcF) * (1 - fwN) * (1 - betN) * boI / bo;
        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet) + qlpF;
        double qc = (state.celula[i - 1].QL * (state.celula[i - 1].bet) + qlcF) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);
        state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
    } else
        state.celula[i].bet = state.celula[i - 1].bet;
}

void applySteadyMassLeakSource(const SteadyStateState &state, int i, double tL, double tH, double bo, double rs, double tmed, double &boI, double &baI, double &fwI) {
    ProFlu fluF;
    // decides the source's fluid: if the ambient pressure is below the
    // pipe pressure, the pipe's fluid; otherwise the fluid defined as
    // ambient fluid
    if (state.celula[i - 1].acsr.fontechk.presT > state.celula[i - 1].acsr.fontechk.pamb) {
        fluF = state.celula[i - 1].acsr.fontechk.fluidoP;
    } else {
        fluF = state.celula[i - 1].acsr.fontechk.fluidoPamb;
    }
    double rholis = state.celula[i - 1].flui.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rholisF = fluF.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double boipr = fluF.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double bainjl = fluF.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double fwinjl = fluF.BSW * bainjl / (boipr + bainjl * fluF.BSW - fluF.BSW * boipr);
    // standard oil flow rate before the source:
    double qostd = 0.;
    if (state.celula[i - 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd = state.celula[i - 1].Mliqini * (1. - state.celula[i - 1].FW) * (1. - state.celula[i - 1].bet) / (bo * rholis);
    // standard oil flow rate of the source:
    double qostd2 = 0.;
    if (fluF.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd2 = state.celula[i - 1].fontemassLR * (1. - fwinjl) / (boipr * rholisF);
    // total gas flow rate at standard conditions: the sum of the gas carried
    // across the left boundary
    // of the cell and the gas associated with the leak
    double qgstd;
    if (fabs(qostd2) > 0.)
        qgstd = qostd * state.celula[i - 1].flui.RGO + qostd2 * fluF.RGO;
    else {
        qgstd = qostd * state.celula[i - 1].flui.RGO + state.celula[i - 1].fontemassGR / (fluF.Deng * kAirDensityAtStandardConditions);
    }
    double hol = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // volume of light components in cell i, following the equations in the report;
    // irrelevant to the steady state, but it must be computed,
    // as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * rs / bo);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;

    if (state.arq.trackRGO == -1) {
        // Accounts for dissolved gas in the gas-oil ratio.
        if (hol > (*state.vg1dSP).localtiny && bet < (1. - (*state.vg1dSP).localtiny * 1e-6) && bsw < (1. - (*state.vg1dSP).localtiny))
            state.celula[i].flui.RGO = state.celula[i - 1].VolLeveST * bo / (hol * (1 - bet) * (1 - bsw));
        if (state.celula[i].flui.RGO > (*state.vg1dSP).RGOMax)
            state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
    } else { // new separator GOR, changed by the IPR
        if (fabs(qostd + qostd2) > (*state.vg1dSP).localtiny * 1e-6)
            state.celula[i].flui.RGO = qgstd / (qostd + qostd2);
        else
            state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
    }
    // new gas density at standard conditions, changed by the leak
    if (fabs(qgstd) > (*state.vg1dSP).localtiny && state.arq.flashCompleto == 0) {
        if (fabs(qostd2) > 0)
            state.celula[i].flui.Deng = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.Deng + qostd2 * fluF.RGO * fluF.Deng) / qgstd;
        else
            state.celula[i].flui.Deng = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.Deng + state.celula[i - 1].fontemassGR / (fluF.Deng * kAirDensityAtStandardConditions)) / qgstd;
    }
    // new CO2 fraction, changed by the leak
    if (fabs(qgstd) > (*state.vg1dSP).localtiny && state.arq.flashCompleto == 0) {
        if (fabs(qostd2) > 0)
            state.celula[i].flui.yco2 = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.yco2 + qostd2 * fluF.RGO * fluF.yco2) / qgstd;
        else
            state.celula[i].flui.yco2 = (qostd * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.yco2 + fluF.yco2 * state.celula[i - 1].fontemassGR / (fluF.Deng * kAirDensityAtStandardConditions)) / qgstd;
    }
    if (state.nfluP > 1 || (*state.vg1dSP).chaverede == 1) {
        // when the model is ASTM. Note that this only makes sense with more than one
        // production fluid in the JSON, or when the simulation is part of a network
        // with several branches feeding others with fluids of different properties
        // in each branch
        if (fabs(qostd + qostd2) > 1e-15 && state.arq.flashCompleto == 0) {
            double denmixSTD = (141.5 / (131.5 + state.celula[i - 1].flui.API)) * qostd +
                               (141.5 / (131.5 + fluF.API)) * qostd2;
            denmixSTD /= (qostd + qostd2);
            state.celula[i].flui.API = 141.5 / denmixSTD - 131.5;
        } else if (state.arq.flashCompleto == 0)
            state.celula[i].flui.API = state.celula[i - 1].flui.API;
        double qw1;
        if ((1. - state.celula[i - 1].flui.BSW) > 0)
            qw1 = qostd * state.celula[i - 1].flui.BSW / (1. - state.celula[i - 1].flui.BSW);
        else
            qw1 = state.celula[i - 1].Mliqini * state.celula[i - 1].FW * (1. - state.celula[i - 1].bet) / (1000. * state.celula[i - 1].flui.Denag);
        double qw2;
        if ((1. - fluF.BSW) > 0)
            qw2 = qostd2 * fluF.BSW / (1. - fluF.BSW);
        else
            qw2 = state.celula[i - 1].fontemassLR * fwinjl / (1000. * fluF.Denag);

        if (fabs(qw1 + qw2 + qostd + qostd2) > 1e-15)
            state.celula[i].flui.BSW = (qw1 + qw2) / (qw1 + qw2 + qostd + qostd2);
        else
            state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW;

        if (fabs(qostd + qostd2) > 1e-15 && state.arq.flashCompleto == 0) {
            // re-evaluates the pairs the dead-oil viscosity model needs
            // (ASTM). This is always done with the same maximum and
            // minimum temperatures to build the pairs
            state.celula[i].flui.TempL = tL;
            state.celula[i].flui.TempH = tH;
            state.celula[i].flui.LVisL = (qostd * state.celula[i - 1].flui.VisOM(tL) + qostd2 * fluF.VisOM(tL)) / (qostd + qostd2);
            state.celula[i].flui.LVisH = (qostd * state.celula[i - 1].flui.VisOM(tH) + qostd2 * fluF.VisOM(tH)) / (qostd + qostd2);
        } else if (state.arq.flashCompleto == 0) {
            state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
            state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
            state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
            state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
        }
    }
    if (state.arq.flashCompleto == 0) {
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    }
    if (state.celula[i - 1].bet > (*state.vg1dSP).localtiny * 1e-6 || fabs(state.celula[i - 1].fontemassCR) > (*state.vg1dSP).localtiny * 1e-6) {
        // re-evaluates the complementary-liquid volume fraction;
        // note that the leak can have a complementary-liquid fraction
        // different from the one at the left of cell i-1
        double boN = state.celula[i].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double baN = state.celula[i].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double fwN = state.celula[i].flui.BSW * baN / (boN + baN * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boN);
        boI = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
        baI = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
        fwI = state.celula[i].flui.BSW * baI / (boI + baI * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boI);
        double qlpF = state.celula[i - 1].fontemassLR / fluF.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double qlcF = state.celula[i - 1].fontemassCR / state.celula[i - 1].acsr.fontechk.fluidocol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double betN = (state.celula[i - 1].QL * state.celula[i - 1].bet + qlcF) / (state.celula[i - 1].QL + qlpF + qlcF);
        double qo = (state.celula[i - 1].QL + qlpF + qlcF) * (1 - fwN) * (1 - betN) * boI / bo;
        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet) + qlpF;
        double qc = (state.celula[i - 1].QL * (state.celula[i - 1].bet) + qlcF) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);
        state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
    } else
        state.celula[i].bet = state.celula[i - 1].bet;
}

void applySteadyMassRadialPorous(const SteadyStateState &state, int i, double tL, double tH, double bo, double ba, double rs, double tmed, double &trF, double &boI, double &waterVolumeFactorInSitu, double &fwI) {
    double rholis = state.celula[i - 1].flui.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rholisF;
    double boipr;
    double baipr;
    double fwipr;
    trF = 0.;
    if (fabs(state.celula[i - 1].fontemassLR) > 1e-15) {
        rholisF = state.celula[i - 1].acsr.radialPoro.flup.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        boipr = state.celula[i - 1].acsr.radialPoro.flup.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        baipr = state.celula[i - 1].acsr.radialPoro.flup.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwipr = state.celula[i - 1].acsr.radialPoro.flup.BSW * baipr / (boipr + baipr * state.celula[i - 1].acsr.radialPoro.flup.BSW - state.celula[i - 1].acsr.radialPoro.flup.BSW * boipr);
    } else {
        rholisF = rholis;
        boipr = bo;
        baipr = ba;
        fwipr = state.celula[i - 1].FW;
    }
    // standard oil flow rate before the source:
    double qostd1 = 0.;
    if (state.celula[i - 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd1 = state.celula[i - 1].Mliqini * (1. - state.celula[i - 1].FW) * (1. - state.celula[i - 1].bet) / (bo * rholis);
    // standard oil flow rate of the source:
    double qostd2 = 0.;
    if (state.celula[i - 1].acsr.radialPoro.flup.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd2 = state.celula[i - 1].fontemassLR * (1. - fwipr) / (boipr * rholisF);
    // total gas flow rate at standard conditions: the sum of the gas carried
    // across the left boundary
    // of the cell and the gas associated with the IPR
    double qgstd = qostd1 * state.celula[i - 1].flui.RGO + qostd2 * state.celula[i - 1].acsr.radialPoro.flup.RGO;
    double hol = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // volume of light components in cell i, following the equations in the report;
    // irrelevant to the steady state, but it must be computed,
    // as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * rs / bo);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;
    if (state.arq.trackRGO == -1) {
        // Accounts for dissolved gas in the gas-oil ratio.
        if (fabs(state.celula[i - 1].fontemassLR) > 1e-15) {
            if (hol > (*state.vg1dSP).localtiny && bet < (1. - (*state.vg1dSP).localtiny) && bsw < (1. - (*state.vg1dSP).localtiny) &&
                fabs(state.celula[i - 1].fontemassLR) > 1e-15)
                state.celula[i].flui.RGO = state.celula[i - 1].VolLeveST * bo / (hol * (1 - bet) * (1 - bsw));
            if (state.celula[i].flui.RGO > (*state.vg1dSP).RGOMax)
                state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
        } else
            state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;

    } else { // new separator GOR, changed by the IPR
        if ((state.celula[i - 1].fontemassLR) > 1e-15 && (state.celula[i - 1].fontemassGR) > 1e-15) {
            if (fabs(qostd1 + qostd2) > (*state.vg1dSP).localtiny * 1e-10)
                state.celula[i].flui.RGO = qgstd / (qostd1 + qostd2);
            else
                state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
        } else
            state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;
    }
    // new gas density at standard conditions, changed by the IPR
    if (state.arq.flashCompleto == 0 && (state.celula[i - 1].fontemassLR) > 1e-15 && (state.celula[i - 1].fontemassGR) > 1e-15 &&
        fabs(qgstd) > 1e-15)
        state.celula[i].flui.Deng = (qostd1 * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.Deng + qostd2 * state.celula[i - 1].acsr.radialPoro.flup.RGO * state.celula[i - 1].acsr.radialPoro.flup.Deng) / qgstd;
    else
        state.celula[i].flui.Deng = state.celula[i - 1].flui.Deng;
    // new CO2 fraction, changed by the liquid source
    if (state.arq.flashCompleto == 0 && (state.celula[i - 1].fontemassLR) > 1e-15 && (state.celula[i - 1].fontemassGR) > 1e-15 && fabs(qgstd) > 1e-15)
        state.celula[i].flui.yco2 = (qostd1 * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.yco2 + qostd2 * state.celula[i - 1].acsr.radialPoro.flup.RGO * state.celula[i - 1].acsr.radialPoro.flup.yco2) / qgstd;
    else
        state.celula[i].flui.yco2 = state.celula[i - 1].flui.yco2;
    if (state.nfluP > 1 || (*state.vg1dSP).chaverede == 1) {
        // when the model is ASTM. Note that this only makes sense with more than one
        // production fluid in the JSON, or when the simulation is part of a network
        // with several branches feeding others with fluids of different properties
        // in each branch
        if (fabs(qostd1 + qostd2) > 1e-15 && state.arq.flashCompleto == 0 &&
            (state.celula[i - 1].fontemassLR) > 1e-15) {
            double denmixSTD = (141.5 / (131.5 + state.celula[i - 1].flui.API)) * qostd1 +
                               (141.5 / (131.5 + state.celula[i - 1].acsr.radialPoro.flup.API)) * qostd2;
            denmixSTD /= (qostd1 + qostd2);
            state.celula[i].flui.API = 141.5 / denmixSTD - 131.5;
        } else if (state.arq.flashCompleto == 0 || fabs(state.celula[i - 1].fontemassLR) <= 1e-15)
            state.celula[i].flui.API = state.celula[i - 1].flui.API;
        double qw1;
        if ((1. - state.celula[i - 1].flui.BSW) > 0)
            qw1 = qostd1 * state.celula[i - 1].flui.BSW / (1. - state.celula[i - 1].flui.BSW);
        else
            qw1 = state.celula[i - 1].Mliqini * state.celula[i - 1].FW * (1. - state.celula[i - 1].bet) / (1000. * state.celula[i - 1].flui.Denag);
        double qw2;
        if ((1. - state.celula[i - 1].acsr.radialPoro.flup.BSW) > 0)
            qw2 = qostd2 * state.celula[i - 1].acsr.radialPoro.flup.BSW / (1. - state.celula[i - 1].acsr.radialPoro.flup.BSW);
        else
            qw2 = state.celula[i - 1].fontemassLR * fwipr / (1000. * state.celula[i - 1].acsr.radialPoro.flup.Denag);

        if (fabs(qw1 + qw2 + qostd1 + qostd2) > 1e-15 &&
            fabs(state.celula[i - 1].fontemassLR) > 1e-15)
            state.celula[i].flui.BSW = ((qw1 + qostd1) * state.celula[i - 1].flui.BSW + (qw2 + qostd2) * state.celula[i - 1].acsr.radialPoro.flup.BSW) / (qw1 + qw2 + qostd1 + qostd2);
        else
            state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW;
        if ((qw1 + qw2) > 1e-15 && (state.celula[i - 1].fontemassLR) > 1e-15)
            state.celula[i].flui.Denag = (qw1 * state.celula[i - 1].flui.Denag +
                                    qw2 * state.celula[i - 1].acsr.radialPoro.flup.Denag) /
                                   (qw1 + qw2);
        else
            state.celula[i].flui.Denag = state.celula[i - 1].flui.Denag;
        if (fabs(qostd1 + qostd2) > 1e-15 && state.arq.flashCompleto == 0 && (state.celula[i - 1].fontemassLR) > 1e-15) {
            // re-evaluates the pairs the dead-oil viscosity model needs
            // (ASTM). This is always done with the same maximum and
            // minimum temperatures to build the pairs
            state.celula[i].flui.TempL = tL;
            state.celula[i].flui.TempH = tH;
            state.celula[i].flui.LVisL = (qostd1 * state.celula[i - 1].flui.VisOM(tL) + qostd2 * state.celula[i - 1].acsr.radialPoro.flup.VisOM(tL)) / (qostd1 + qostd2);
            state.celula[i].flui.LVisH = (qostd1 * state.celula[i - 1].flui.VisOM(tH) + qostd2 * state.celula[i - 1].acsr.radialPoro.flup.VisOM(tH)) / (qostd1 + qostd2);
        } else if (state.arq.flashCompleto == 0 || fabs(state.celula[i - 1].fontemassLR) <= 1e-15) { // without liquid flow
            state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
            state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
            state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
            state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
        }
    }
    if (state.arq.flashCompleto == 0) {
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    }
    if (state.celula[i - 1].bet > (*state.vg1dSP).localtiny * 1e-6 && fabs(state.celula[i - 1].fontemassLR) > 1e-15) {
        // re-evaluates the complementary-liquid volume fraction;
        // note that the IPR can have a complementary-liquid fraction
        // different from the one at the left of cell i-1
        double boN = state.celula[i].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double baN = state.celula[i].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double fwN = state.celula[i].flui.BSW * baN / (boN + baN * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boN);
        boI = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
        waterVolumeFactorInSitu = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
        fwI = state.celula[i].flui.BSW * waterVolumeFactorInSitu / (boI + waterVolumeFactorInSitu * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boI);
        double qlpF = state.celula[i - 1].fontemassLR / state.celula[i - 1].acsr.radialPoro.flup.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double qlcF = 0.;
        double betN = (state.celula[i - 1].QL * state.celula[i - 1].bet + qlcF) / (state.celula[i - 1].QL + qlpF + qlcF);
        double qo = (state.celula[i - 1].QL + qlpF + qlcF) * (1 - fwN) * (1 - betN) * boI / bo;
        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet) + qlpF;
        double qc = (state.celula[i - 1].QL * (state.celula[i - 1].bet) + qlcF) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);
        state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
    } else
        state.celula[i].bet = state.celula[i - 1].bet;
}

void applySteadyMassPorous2D(const SteadyStateState &state, int i, double tL, double tH, double bo, double ba, double rs, double tmed, double &trF, double &boI, double &waterVolumeFactorInSitu, double &fwI) {
    double rholis = state.celula[i - 1].flui.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rholisF;
    double boipr;
    double baipr;
    double fwipr;
    trF = 0.;
    if (fabs(state.celula[i - 1].fontemassLR) > 1e-15) {
        rholisF = state.celula[i - 1].acsr.poroso2D.dados.flup.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        boipr = state.celula[i - 1].acsr.poroso2D.dados.flup.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        baipr = state.celula[i - 1].acsr.poroso2D.dados.flup.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwipr = state.celula[i - 1].acsr.poroso2D.dados.transfer.BSW * baipr / (boipr + baipr * state.celula[i - 1].acsr.poroso2D.dados.transfer.BSW - state.celula[i - 1].acsr.poroso2D.dados.transfer.BSW * boipr);
    } else {
        rholisF = rholis;
        boipr = bo;
        baipr = ba;
        fwipr = state.celula[i - 1].FW;
    }
    // standard oil flow rate before the source:
    double qostd1 = 0.;
    if (state.celula[i - 1].flui.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd1 = state.celula[i - 1].Mliqini * (1. - state.celula[i - 1].FW) * (1. - state.celula[i - 1].bet) / (bo * rholis);
    // standard oil flow rate of the source:
    double qostd2 = 0.;
    if (state.celula[i - 1].acsr.poroso2D.dados.flup.dStockTankVaporMassFraction < 1. - 1e-15)
        qostd2 = state.celula[i - 1].fontemassLR * (1. - fwipr) / (boipr * rholisF);
    // total gas flow rate at standard conditions: the sum of the gas carried
    // across the left boundary
    // of the cell and the gas associated with the IPR
    double qgstd = qostd1 * state.celula[i - 1].flui.RGO + qostd2 * state.celula[i - 1].acsr.poroso2D.dados.flup.RGO;
    double hol = 1 - state.celula[i - 1].alf;
    double bet = state.celula[i - 1].bet;
    double bsw = state.celula[i - 1].FW;
    double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
    double rhogST = state.celula[i - 1].flui.Deng * kAirDensityAtStandardConditions;
    // volume of light components in cell i, following the equations in the report;
    // irrelevant to the steady state, but it must be computed,
    // as the transient takes it as input
    state.celula[i - 1].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * rs / bo);
    if (state.celula[i - 1].VolLeveST < 1e-15)
        state.celula[i - 1].VolLeveST = 0.;
    if (state.arq.trackRGO == -1) {
        // Accounts for dissolved gas in the gas-oil ratio.
        if (fabs(state.celula[i - 1].fontemassLR) > 1e-15) {
            if (hol > (*state.vg1dSP).localtiny && bet < (1. - (*state.vg1dSP).localtiny) && bsw < (1. - (*state.vg1dSP).localtiny) &&
                fabs(state.celula[i - 1].fontemassLR) > 1e-15)
                state.celula[i].flui.RGO = state.celula[i - 1].VolLeveST * bo / (hol * (1 - bet) * (1 - bsw));
            if (state.celula[i].flui.RGO > (*state.vg1dSP).RGOMax)
                state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
        } else
            state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;

    } else { // new separator GOR, changed by the IPR
        if ((state.celula[i - 1].fontemassLR) > 1e-15 && (state.celula[i - 1].fontemassGR) > 1e-15) {
            if (fabs(qostd1 + qostd2) > (*state.vg1dSP).localtiny * 1e-10)
                state.celula[i].flui.RGO = qgstd / (qostd1 + qostd2);
            else
                state.celula[i].flui.RGO = (*state.vg1dSP).RGOMax;
        } else
            state.celula[i].flui.RGO = state.celula[i - 1].flui.RGO;
    }
    // new gas density at standard conditions, changed by the IPR
    if (state.arq.flashCompleto == 0 && (state.celula[i - 1].fontemassLR) > 1e-15 && (state.celula[i - 1].fontemassGR) > 1e-15 &&
        fabs(qgstd) > 1e-15)
        state.celula[i].flui.Deng = (qostd1 * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.Deng + qostd2 * state.celula[i - 1].acsr.poroso2D.dados.flup.RGO * state.celula[i - 1].acsr.poroso2D.dados.flup.Deng) / qgstd;
    else
        state.celula[i].flui.Deng = state.celula[i - 1].flui.Deng;
    // new CO2 fraction, changed by the liquid source
    if (state.arq.flashCompleto == 0 && (state.celula[i - 1].fontemassLR) > 1e-15 && (state.celula[i - 1].fontemassGR) > 1e-15 && fabs(qgstd) > 1e-15)
        state.celula[i].flui.yco2 = (qostd1 * state.celula[i - 1].flui.RGO * state.celula[i - 1].flui.yco2 + qostd2 * state.celula[i - 1].acsr.poroso2D.dados.flup.RGO * state.celula[i - 1].acsr.poroso2D.dados.flup.yco2) / qgstd;
    else
        state.celula[i].flui.yco2 = state.celula[i - 1].flui.yco2;
    if (state.nfluP > 1 || (*state.vg1dSP).chaverede == 1) {
        // when the model is ASTM. Note that this only makes sense with more than one
        // production fluid in the JSON, or when the simulation is part of a network
        // with several branches feeding others with fluids of different properties
        // in each branch
        if (fabs(qostd1 + qostd2) > 1e-15 && state.arq.flashCompleto == 0 &&
            (state.celula[i - 1].fontemassLR) > 1e-15) {
            double denmixSTD = (141.5 / (131.5 + state.celula[i - 1].flui.API)) * qostd1 +
                               (141.5 / (131.5 + state.celula[i - 1].acsr.poroso2D.dados.flup.API)) * qostd2;
            denmixSTD /= (qostd1 + qostd2);
            state.celula[i].flui.API = 141.5 / denmixSTD - 131.5;
        } else if (state.arq.flashCompleto == 0 || (state.celula[i - 1].fontemassLR) <= 1e-15)
            state.celula[i].flui.API = state.celula[i - 1].flui.API;
        double qw1;
        if ((1. - state.celula[i - 1].flui.BSW) > 0)
            qw1 = qostd1 * state.celula[i - 1].flui.BSW / (1. - state.celula[i - 1].flui.BSW);
        else
            qw1 = state.celula[i - 1].Mliqini * state.celula[i - 1].FW * (1. - state.celula[i - 1].bet) / (1000. * state.celula[i - 1].flui.Denag);
        double qw2;
        if ((1. - state.celula[i - 1].acsr.poroso2D.dados.transfer.BSW) > 0)
            qw2 = qostd2 * state.celula[i - 1].acsr.poroso2D.dados.transfer.BSW / (1. - state.celula[i - 1].acsr.poroso2D.dados.transfer.BSW);
        else
            qw2 = state.celula[i - 1].fontemassLR * fwipr / (1000. * state.celula[i - 1].acsr.poroso2D.dados.flup.Denag);

        if (fabs(qw1 + qw2 + qostd1 + qostd2) > 1e-15 &&
            (state.celula[i - 1].fontemassLR) > 1e-15)
            state.celula[i].flui.BSW = ((qw1 + qostd1) * state.celula[i - 1].flui.BSW + (qw2 + qostd2) * state.celula[i - 1].acsr.poroso2D.dados.transfer.BSW) / (qw1 + qw2 + qostd1 + qostd2);
        else
            state.celula[i].flui.BSW = state.celula[i - 1].flui.BSW;
        if (fabs(qw1 + qw2) > 1e-15 &&
            (state.celula[i - 1].fontemassLR) > 1e-15)
            state.celula[i].flui.Denag = (qw1 * state.celula[i - 1].flui.Denag +
                                    qw2 * state.celula[i - 1].acsr.poroso2D.dados.flup.Denag) /
                                   (qw1 + qw2);
        else
            state.celula[i].flui.Denag = state.celula[i - 1].flui.Denag;
        if (fabs(qostd1 + qostd2) > 1e-15 && state.arq.flashCompleto == 0 && (state.celula[i - 1].fontemassLR) > 1e-15) {
            // re-evaluates the pairs the dead-oil viscosity model needs
            // (ASTM). This is always done with the same maximum and
            // minimum temperatures to build the pairs
            state.celula[i].flui.TempL = tL;
            state.celula[i].flui.TempH = tH;
            state.celula[i].flui.LVisL = (qostd1 * state.celula[i - 1].flui.VisOM(tL) + qostd2 * state.celula[i - 1].acsr.poroso2D.dados.flup.VisOM(tL)) / (qostd1 + qostd2);
            state.celula[i].flui.LVisH = (qostd1 * state.celula[i - 1].flui.VisOM(tH) + qostd2 * state.celula[i - 1].acsr.poroso2D.dados.flup.VisOM(tH)) / (qostd1 + qostd2);
        } else if (state.arq.flashCompleto == 0 || fabs(state.celula[i - 1].fontemassLR) <= 1e-15) { // without liquid flow
            state.celula[i].flui.TempL = state.celula[i - 1].flui.TempL;
            state.celula[i].flui.TempH = state.celula[i - 1].flui.TempH;
            state.celula[i].flui.LVisL = state.celula[i - 1].flui.LVisL;
            state.celula[i].flui.LVisH = state.celula[i - 1].flui.LVisH;
        }
    }
    if (state.arq.flashCompleto == 0) {
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    }
    if (state.celula[i - 1].bet > (*state.vg1dSP).localtiny * 1e-6 && fabs(state.celula[i - 1].fontemassLR) > 1e-15) {
        // re-evaluates the complementary-liquid volume fraction;
        // note that the IPR can have a complementary-liquid fraction
        // different from the one at the left of cell i-1
        double boN = state.celula[i].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double baN = state.celula[i].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double fwN = state.celula[i].flui.BSW * baN / (boN + baN * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boN);
        boI = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
        waterVolumeFactorInSitu = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
        fwI = state.celula[i].flui.BSW * waterVolumeFactorInSitu / (boI + waterVolumeFactorInSitu * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boI);
        double qlpF = state.celula[i - 1].fontemassLR / state.celula[i - 1].acsr.poroso2D.dados.flup.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp);
        double qlcF = 0.;
        double betN = (state.celula[i - 1].QL * state.celula[i - 1].bet + qlcF) / (state.celula[i - 1].QL + qlpF + qlcF);
        double qo = (state.celula[i - 1].QL + qlpF + qlcF) * (1 - fwN) * (1 - betN) * boI / bo;
        double qw;
        if (fwI < (1 - (*state.vg1dSP).localtiny))
            qw = fwI * qo / (1 - fwI);
        else
            qw = state.celula[i - 1].QL * (1 - state.celula[i - 1].bet) + qlpF;
        double qc = (state.celula[i - 1].QL * (state.celula[i - 1].bet) + qlcF) * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp) / state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);
        state.celula[i].bet = fabs(qc) / (fabs(qo) + fabs(qw) + fabs(qc));
    } else
        state.celula[i].bet = state.celula[i - 1].bet;
}

void finalizeSteadyMassWithLiquid(const SteadyStateState &state, int i, double fwI, double tmed, double pmed, double &rhog, double &rhol) {
    double qo = 0.;
    if (state.arq.tipoFluido == 0) {
        double rs = state.celula[i].flui.RS(pmed, tmed);
        double bo = state.celula[i].flui.BOFunc(pmed, tmed, rs);
        rs = rs * 6.29 / 35.31467;
        double rhogstd = state.celula[i].flui.Deng * kAirDensityAtStandardConditions;
        double rhololeostd = 1000. * 141.5 / (131.5 + state.celula[i].flui.API);
        double rhoa = state.celula[i].flui.Denag * 1000.;

        double denom = state.celula[i].flui.RGO * rhogstd + rhololeostd;
        if (fabs(1 - state.celula[i].flui.BSW) > (*state.vg1dSP).localtiny) {
            denom += rhoa * state.celula[i].flui.BSW / (1 - state.celula[i].flui.BSW);
            if (fabs(1 - state.celula[i].bet) > (*state.vg1dSP).localtiny * 1e-6 && fabs(state.celula[i].bet) > (*state.vg1dSP).localtiny * 1e-10) {
                denom += (state.celula[i].fluicol.MasEspFlu(pmed, tmed) * state.celula[i].bet / (1 - state.celula[i].bet)) * bo * (1. + fwI / (1 - fwI));
            }
        }
        if (fabs(1 - state.celula[i].bet) > (*state.vg1dSP).localtiny * 1e-6 && fabs(1 - state.celula[i].flui.BSW) > (*state.vg1dSP).localtiny)
            qo = state.celula[i].MC / denom;

        if (fabs(1 - state.celula[i].bet) > (*state.vg1dSP).localtiny * 1e-6 && fabs(1 - state.celula[i].flui.BSW) > (*state.vg1dSP).localtiny) {
            if ((*state.vg1dSP).tipoFluidoRedeGlob == 0)
                state.celula[i].Mliqini = state.celula[i].MC - (state.celula[i].flui.RGO - rs) * rhogstd * qo;
            else {
                double masoleo = qo * bo * state.celula[i].flui.MasEspoleo(pmed, tmed, rs) + qo * rhoa * state.celula[i].flui.BSW / (1 - state.celula[i].flui.BSW);
                state.celula[i].Mliqini = masoleo + state.celula[i].MComp;
            }
        } else
            state.celula[i].Mliqini = state.celula[i].MC - (state.celula[i - 1].MC - state.celula[i - 1].Mliqini) - state.celula[i - 1].fontemassGR;
    } else {
        double tit = state.celula[i].flui.FracMass(pmed, tmed);
        state.celula[i].Mliqini = state.celula[i].MC * (1. - tit);
    }
    state.celula[i - 1].MliqiniR = state.celula[i].Mliqini;
    if (i < state.ncel)
        state.celula[i + 1].MliqiniL = state.celula[i].Mliqini;
    pmed = state.celula[i].presaux + state.celula[i - 1].acsr.dpB / units::kPascalPerKgfPerCm2;
    rhog = state.celula[i].rgCi = state.celula[i].flui.MasEspGas(pmed, tmed);

    // densities at the cell's left interface
    state.celula[i].rpCi = state.celula[i].flui.MasEspLiq(pmed, tmed);
    state.celula[i].rcCi = state.celula[i].fluicol.MasEspFlu(pmed, tmed);
    rhol = (1 - state.celula[i].bet) * state.celula[i].rpCi + state.celula[i].bet * state.celula[i].rcCi;
    // volumetric flow rates:
    state.celula[i].QL = state.celula[i].Mliqini / rhol;
    if (i < state.ncel)
        state.celula[i + 1].QLL = state.celula[i].QL;
    state.celula[i - 1].QLR = state.celula[i].QL;
    state.celula[i].QG = (state.celula[i].MC - state.celula[i].Mliqini) / rhog;
}

void finalizeSteadyMassNoFlow(const SteadyStateState &state, int i) {
    // With no flow, the void fraction carries over from the previous cell.
    state.celula[i].alf = state.celula[i - 1].alf;
    publishSteadyVoidFraction(state, i);
    publishSteadyComplementaryFraction(state, i);
}

void finalizeSteadyMassLiquidOnly(const SteadyStateState &state, int i) {
    state.celula[i].alf = 0.;
    publishSteadyVoidFraction(state, i);
    publishSteadyComplementaryFraction(state, i);
}

void finalizeSteadyMassGasOnly(const SteadyStateState &state, int i) {
    state.celula[i].alf = 1.;
    publishSteadyVoidFraction(state, i);
    state.celula[i].c0 = 1.;
    state.celula[i].ud = 0.;
    publishSteadyComplementaryFraction(state, i);
}

void finalizeSteadyMassTwoPhase(const SteadyStateState &state, const SteadyDependencies &dependencies, int i, double rhog, double rhol) {
    double c0 = 1.;
    double ud = 0.;
    if (fabs(state.celula[i].QL) > (*state.vg1dSP).localtiny * 1e-6) {
        if (state.arq.tipoModeloDrift == 1) {
            if (state.iterperm == 0) { // first estimate, first iteration
                // the no-slip void fraction is used, since the correlation that gives the
                // void fraction depends on the void fraction itself
                if ((fabs(state.celula[i].QG) + fabs(state.celula[i].QL)) > (*state.vg1dSP).localtiny) {
                    if (state.monitConvPerm > 0.01)
                        state.celula[i].alf = fabs(state.celula[i].QG) /
                                        (fabs(state.celula[i].QG) + fabs(state.celula[i].QL));
                    driftflux::coefficient::steadyState(dependencies.closure, i, c0, ud);
                } else
                    state.celula[i].alf = 0.;
                publishSteadyVoidFraction(state, i);
            }
            if (fabs(rhog) / rhol > 0.9) {
                c0 = 1.;
                ud = 0.;
            }

            // at steady state, the void fraction comes from the slip relations,
            // so this is where Co and Ud are obtained:
            else if (fabs(state.celula[i].QG) > (*state.vg1dSP).localtiny && fabs(state.celula[i].QL) > (*state.vg1dSP).localtiny * 1e-6)
                driftflux::coefficient::steadyState(dependencies.closure, i, c0, ud);
            state.celula[i].c0 = c0;
            state.celula[i].ud = ud;
            double area = state.celula[i].duto.area;
            if (fabs(state.celula[i].QG + state.celula[i].QL) > (*state.vg1dSP).localtiny) {
                // void fraction with slip:
                state.celula[i].alf = state.celula[i].QG / (c0 * (state.celula[i].QG + state.celula[i].QL) + ud * area);
                double alfHomo = state.celula[i].QG / (state.celula[i].QG + state.celula[i].QL);
                if (state.celula[i].alf > 1. - 1e-15 || state.celula[i].alf < 1e-15)
                    state.celula[i].alf = alfHomo;

            } else
                state.celula[i].alf = 0.;
            if (state.celula[i].alf > (1 - (*state.vg1dSP).localtiny) && fabs(state.celula[i].QG + state.celula[i].QL) > (*state.vg1dSP).localtiny)
                state.celula[i].alf = fabs(state.celula[i].QG) / fabs(state.celula[i].QG + state.celula[i].QL);
            else if (state.celula[i].alf > (1 - (*state.vg1dSP).localtiny))
                state.celula[i].alf = 1.;
        } else {
            double holdup;
            double frictionGrad;
            double gravityGrad;
            double totalGrad;
            double reynolds;
            unsigned char flowType;
            executarCorrelacao(state.celula, i, 0, state.arq.AceleraConvergPerm,
                               state.celula[i - 1].correlacaoMR2,
                               holdup, frictionGrad, gravityGrad, totalGrad,
                               reynolds, flowType);
           if(state.celula[i - 1].correlacaoMR2==16 || state.celula[i - 1].correlacaoMR2==51){
            if(flowType=='1' || flowType=='2')state.celula[i].arranjo=0;
            if(flowType=='3')state.celula[i].arranjo=1;
            if(flowType=='4')state.celula[i].arranjo=2;
            if(flowType=='6')state.celula[i].arranjo=-1;
            if(flowType=='5')state.celula[i].arranjo=-2;
           }
           else{
        	   if(flowType=='1')state.celula[i].arranjo=1;
        	   if(flowType=='2')state.celula[i].arranjo=2;
               if(flowType=='3')state.celula[i].arranjo=3;
               if(flowType=='4')state.celula[i].arranjo=4;
               if(flowType=='6')state.celula[i].arranjo=5;
               if(flowType=='5')state.celula[i].arranjo=6;
           }
            state.celula[i].alf = 1. - holdup;
        }
    } else {
        state.celula[i].alf = 1.;
    }
    if (state.celula[i].alf < 0.)
        state.celula[i].alf = 0.;
    else if (state.celula[i].alf > 1.)
        state.celula[i].alf = 1.;
    // updates the volume fractions of cell i kept in
    // other cells, including the "previous time" values, which do not
    // matter to the steady problem but do if the steady result
    // starts the transient solution:
    publishSteadyVoidFraction(state, i);
    publishSteadyComplementaryFraction(state, i);
}

void refreshSeedCompositionalProperties(const SteadyStateState &state, double pchute,
                                        ProFlu &sourceFluid, int gasMode, DryGasFlashTarget target) {
    if (state.arq.flashCompleto != 2)
        return;
    if (target == DryGasFlashTarget::sourceFluid) {
        if (state.arq.tabelaDinamica == 0)
            state.celula[0].flui.atualizaPropComp(pchute, state.celula[0].temp);
        sourceFluid.atualizaPropComp(pchute, state.celula[0].temp, -1, nullptr, nullptr, gasMode);
    } else {
        if (state.arq.tabelaDinamica == 0)
            state.celula[0].flui.atualizaPropComp(pchute, state.celula[0].temp, -1, nullptr, nullptr, gasMode);
        sourceFluid.atualizaPropComp(pchute, state.celula[0].temp);
    }
}

InitialPhaseFractions wetGasSeedFractions(const SteadyStateState &state, double pressureGuess) {
    auto &source = state.celula[0].acsr.injg;
    InitialPhaseFractions fractions;
    const double masgas = source.VMas(pressureGuess, state.celula[0].temp);
    double tit;
    if (state.arq.flashCompleto != 2)
        tit = source.FluidoPro.FracMassHidra(1., 20.);
    else
        tit = source.FluidoPro.dStockTankVaporMassFraction;
    const double totalMassFlowRate = masgas / tit;
    tit = source.FluidoPro.FracMassHidra(pressureGuess, state.celula[0].temp);
    const double gasVolumeFlowRate = totalMassFlowRate * tit /
                  source.FluidoPro.MasEspGas(pressureGuess, state.celula[0].temp);
    const double liquidVolumeFlowRate = totalMassFlowRate * (1. - tit) /
                  source.FluidoPro.MasEspLiq(pressureGuess, state.celula[0].temp);
    double complementaryVolumeFlowRate = source.razCompGas *
                   source.QGas * source.fluidocol.MasEspFlu(1., 20.) /
                   source.fluidocol.MasEspFlu(pressureGuess, state.celula[0].temp);
    complementaryVolumeFlowRate /= units::kSecondsPerDay;
    fractions.voidFraction = gasVolumeFlowRate / (liquidVolumeFlowRate + complementaryVolumeFlowRate + gasVolumeFlowRate);
    if ((fabs(complementaryVolumeFlowRate) + fabs(liquidVolumeFlowRate)) > 1e-15)
        fractions.complementaryLiquidFraction = fabs(complementaryVolumeFlowRate) / (fabs(complementaryVolumeFlowRate) + fabs(liquidVolumeFlowRate));
    else
        fractions.complementaryLiquidFraction = 0.;
    return fractions;
}

InitialPhaseFractions seedFirstCellVoidFraction(const SteadyStateState &state,
                                                const SteadyDependencies &dependencies,
                                                double pchute,
                                                DryGasFlashTarget dryGasFlashTarget) {
    switch (state.celula[0].acsr.tipo) {
    case kAccessoryNone: {
        InitialPhaseFractions fractions;
        state.celula[0].temp = state.arq.celp[0].textern;
        fractions.voidFraction = 1.;
        fractions.complementaryLiquidFraction = 0.;
        if (state.arq.flashCompleto == 2 && state.arq.tabelaDinamica == 0)
            state.celula[0].flui.atualizaPropComp(pchute, state.celula[0].temp);
        return fractions;
    }
    case kAccessoryGasInjection: {
        auto &source = state.celula[0].acsr.injg;
        state.celula[0].temp = source.temp;
        refreshSeedCompositionalProperties(state, pchute, source.FluidoPro,
                                            source.seco, dryGasFlashTarget);
        if (source.seco == 1)
            return {1., 0.};
        return wetGasSeedFractions(state, pchute);
    }
    case kAccessoryLiquidInjection: {
        auto &source = state.celula[0].acsr.injl;
        InitialPhaseFractions fractions;
        state.celula[0].temp = source.temp;
        refreshSeedCompositionalProperties(state, pchute, source.FluidoPro);
        const double gasVolumeFlowRate = source.QLiq * (1 - source.bet) *
                      (1. - source.FluidoPro.BSW) *
                      (source.FluidoPro.RGO -
                       source.FluidoPro.rDgD * source.FluidoPro.RS(pchute, state.celula[0].temp) * 6.29 / 35.31467) *
                      source.FluidoPro.Deng * kAirDensityAtStandardConditions / source.FluidoPro.MasEspGas(pchute, state.celula[0].temp);
        const double liquidVolumeFlowRate = source.QLiq * (1 - source.bet) *
                          (1. - source.FluidoPro.BSW) * source.FluidoPro.BOFunc(pchute, state.celula[0].temp) +
                      source.QLiq * (1 - source.bet) *
                          source.FluidoPro.BSW * source.FluidoPro.BAFunc(pchute, state.celula[0].temp) +
                      source.QLiq * source.bet;
        fractions.voidFraction = gasVolumeFlowRate / (liquidVolumeFlowRate + gasVolumeFlowRate);
        fractions.complementaryLiquidFraction = source.bet;
        return fractions;
    }
    case kAccessoryInflowPerformance: {
        auto &source = state.celula[0].acsr.ipr;
        InitialPhaseFractions fractions;
        state.celula[0].temp = source.Tres;
        refreshSeedCompositionalProperties(state, pchute, source.FluidoPro);
        const double gasVolumeFlowRate = source.MasG(pchute, state.celula[0].temp) /
                      source.FluidoPro.MasEspGas(pchute, state.celula[0].temp);
        const double liquidVolumeFlowRate = source.MasL(pchute, state.celula[0].temp) /
                      source.FluidoPro.MasEspLiq(pchute, state.celula[0].temp);
        fractions.voidFraction = gasVolumeFlowRate / (liquidVolumeFlowRate + gasVolumeFlowRate);
        fractions.complementaryLiquidFraction = 0.;
        return fractions;
    }
    case kAccessoryRadialPorous: {
        auto &source = state.celula[0].acsr.radialPoro;
        InitialPhaseFractions fractions;
        state.celula[0].temp = source.tRes;
        state.celula[0].pres = pchute;
        refreshSeedCompositionalProperties(state, pchute, source.flup);
        sources::renewSourceTerms(dependencies.sources, 0);
        const double gasVolumeFlowRate = source.fluxIniG /
                      source.flup.MasEspGas(pchute, state.celula[0].temp);
        const double liquidVolumeFlowRate = (source.fluxIni + source.fluxIniA) /
                      source.flup.MasEspLiq(pchute, state.celula[0].temp);
        fractions.voidFraction = gasVolumeFlowRate / (liquidVolumeFlowRate + gasVolumeFlowRate);
        fractions.complementaryLiquidFraction = 0.;
        state.celula[0].flui.BSW = source.flup.BSW;
        return fractions;
    }
    case kAccessoryPorous2D: {
        auto &source = state.celula[0].acsr.poroso2D;
        InitialPhaseFractions fractions;
        state.celula[0].temp = source.dados.tRes;
        state.celula[0].pres = pchute;
        refreshSeedCompositionalProperties(state, pchute, source.dados.flup);
        sources::renewSourceTerms(dependencies.sources, 0);
        const double gasVolumeFlowRate = source.dados.transfer.fluxIniG /
                      source.dados.flup.MasEspGas(pchute, state.celula[0].temp);
        const double liquidVolumeFlowRate = (source.dados.transfer.fluxIni + source.dados.transfer.fluxIniA) /
                      source.dados.flup.MasEspLiq(pchute, state.celula[0].temp);
        fractions.voidFraction = gasVolumeFlowRate / (liquidVolumeFlowRate + gasVolumeFlowRate);
        fractions.complementaryLiquidFraction = 0.;
        state.celula[0].flui.BSW = source.dados.transfer.BSW;
        return fractions;
    }
    case kAccessoryMultipleSource: {
        auto &source = state.celula[0].acsr.injm;
        InitialPhaseFractions fractions;
        state.celula[0].temp = source.temp;
        refreshSeedCompositionalProperties(state, pchute, source.FluidoPro);
        if (source.condTermo == 0) {
            state.celula[0].pres = pchute;
            sources::renewSourceTerms(dependencies.sources, 0);
        }
        const double gasVolumeFlowRate = source.MassG /
                      source.FluidoPro.MasEspGas(pchute, state.celula[0].temp);
        const double liquidVolumeFlowRate = source.MassP /
                          source.FluidoPro.MasEspLiq(pchute, state.celula[0].temp) +
                      source.MassC /
                          source.fluidocol.MasEspFlu(pchute, state.celula[0].temp);
        // A zero-rate source, which stands in for a missing inlet source, seeds gas on a
        // descending inlet and liquid otherwise.
        if (fabs(liquidVolumeFlowRate + gasVolumeFlowRate) > 1e-15)
            fractions.voidFraction = gasVolumeFlowRate / (liquidVolumeFlowRate + gasVolumeFlowRate);
        else if (state.celula[0].duto.teta < 0.)
            fractions.voidFraction = 1.;
        else
            fractions.voidFraction = 0.;
        fractions.complementaryLiquidFraction = 0.;
        return fractions;
    }
    default: {
        InitialPhaseFractions fractions;
        state.celula[0].temp = state.arq.celp[0].textern;
        if (state.arq.flashCompleto == 2 && state.arq.tabelaDinamica == 0)
            state.celula[0].flui.atualizaPropComp(pchute, state.celula[0].temp);
        fractions.voidFraction = 1.;
        fractions.complementaryLiquidFraction = 0.;
        return fractions;
    }
    }
}

void initializeClosedSourceBoundary(const SteadyStateState &state) {
    state.celula[0].tempL = state.celula[0].temp;
    state.celula[1].tempL = state.celula[0].temp;
    state.celula[0].tempini = state.celula[0].temp;

    state.celula[0].ML = 0.;
    state.celula[0].MC = 0.;
    state.celula[1].ML = 0.;
    state.celula[0].MliqiniL = 0.;
    state.celula[0].Mliqini = 0.;
    state.celula[1].MliqiniL = 0.;
    state.celula[0].MComp = 0.;
    state.celula[0].QLL = 0.;
    state.celula[0].QL = 0;
    state.celula[1].QLL = 0.;
    state.celula[0].QG = 0.;
}

void resetProductionMarchInlet(const SteadyStateState &state, double pressureGuess,
                               const InitialPhaseFractions &fractions) {
    state.celula[0].presauxL = pressureGuess;
    state.celula[0].presLini = pressureGuess;
    state.celula[0].presL = pressureGuess;
    state.celula[0].pres = pressureGuess;
    state.celula[1].presL = pressureGuess;
    state.celula[0].presini = pressureGuess;
    state.celula[1].presLini = pressureGuess;
    state.celula[0].presaux = pressureGuess;
    state.celula[1].presauxL = pressureGuess;

    state.celula[0].alf = fractions.voidFraction;
    state.celula[0].alfini = fractions.voidFraction;
    state.celula[0].bet = fractions.complementaryLiquidFraction;
    state.celula[0].betini = fractions.complementaryLiquidFraction;
    state.celula[1].alfL = state.celula[0].alf;
    state.celula[1].alfLini = state.celula[0].alf;
    state.celula[0].alfPigD = state.celula[0].alf;
    state.celula[0].alfPigDini = state.celula[0].alf;
    state.celula[0].alfPigE = state.celula[0].alf;
    state.celula[0].alfPigEini = state.celula[0].alf;
    state.celula[1].betL = state.celula[0].bet;
    state.celula[1].betLini = state.celula[0].bet;
    state.celula[0].betPigD = state.celula[0].bet;
    state.celula[0].betPigDini = state.celula[0].bet;
    state.celula[0].betPigE = state.celula[0].bet;
    state.celula[0].betPigEini = state.celula[0].bet;
    state.celula[0].betI = state.celula[0].bet;
    state.celula[1].betLI = state.celula[0].bet;
}

/// Solves the gas line at steady state under its inlet condition. With the
/// injection pressure given, marches the line when the injection choke is not
/// throttling, and searches its pressure (tertiary) when it is. With the flow
/// rate given, searches its pressure (secondary).
void solveGasLineSteady(const SteadyStateState &state, const SteadyDependencies &dependencies, InjectionPressureCondition) {
    // march for the injection-pressure case
    if (state.arq.chokes.abertura[0] >= 0.2) { // injection choke inactive
        marchGasSteady(state, dependencies);
    } else
        steady::searchGasPressureSteadyTertiary(dependencies.search, dependencies); // injection choke active
}

void solveGasLineSteady(const SteadyStateState &state, const SteadyDependencies &dependencies, InjectionFlowRateCondition) {
    steady::searchGasPressureSteadySecondary(dependencies.search, dependencies); // gas-line march for the injection-flow-rate case
}

/// Before the first march, a pressure condition lets the gas-line pressure at
/// the valves be estimated by hydrostatics, and the valves' injection computed
/// from it. Under a flow-rate condition there is nothing to estimate: the valves
/// share the given rate.
void estimateValveGasPressure(const SteadyStateState &state, InjectionPressureCondition) {
    gasLineHydrostatic(state);
}

void estimateValveGasPressure(const SteadyStateState &, InjectionFlowRateCondition) {}

void marchGasLineAndCoupleAnnulus(const SteadyStateState &state, const SteadyDependencies &dependencies, double pchute) {
    if (pchute > 0 && state.arq.lingas > 0 && state.arq.nvalvgas > 0) {
        withGasInletCondition(state.celulaG[0].tipoCC,
                              [&](auto condition) { solveGasLineSteady(state, dependencies, condition); });
    }

    if (state.arq.acopColAnulPermForte > 0 && state.arq.lingas > 0 && state.thermalSourceDisabled == 0) {
        refreshProperties(state);
        refreshSteadyThermalVelocities(state);
        computePseudoTransientTimeStep(state);
        gaslift::connectTubing(dependencies.gasLift);
        for (int kontaPseudo = 0; kontaPseudo < state.arq.acopColAnulPermForte; kontaPseudo++) {
            for (int iterm = 0; iterm <= state.ncelGas; iterm++)
                state.celulaG[iterm].tempini = state.celulaG[iterm].temp;
            for (int iterm = 1; iterm <= state.ncelGas; iterm++) {
                thermal::computeGasTemperature(dependencies.thermal, iterm, state.celulaG[iterm - 1].tempini, 1);
            }
            state.celula[0].tempini = state.celula[0].temp;
            state.celula[1].tempLini = state.celula[1].tempL;
            state.celula[1].tempL = state.celula[0].temp;
            for (int iterm = 1; iterm <= state.ncel; iterm++) {
                state.celula[iterm].tempini = state.celula[iterm].temp;
            }
            for (int iterm = 1; iterm <= state.ncel; iterm++) {
                thermal::computeTemperature(dependencies.thermal, iterm, state.celula[iterm].tempini, 1);
            }
            refreshProperties(state);
            computePseudoTransientTimeStep(state);
            gaslift::connectTubing(dependencies.gasLift);
        }
    }
}

bool advanceProductionCells(const SteadyStateState &state, const SteadyDependencies &dependencies, double pchute, int &i, double &abortValue) {
    while (i <= state.ncel && state.celula[i - 1].pres >= kMarchMinimumPressure && fabs(pchute - state.celula[0].pres) < (*state.vg1dSP).localtiny) {

        advanceUpstreamSteadyPressure(state, i, 0); // march step to get the pressure at the left boundary
        // of cell i
        // checks whether something went wrong:
        if (state.arq.usaTabela == 1 && (state.arq.tabent.pmax - state.celula[i].presaux) < (*state.vg1dSP).localtiny) {
            abortValue = kSteadyMarchLimit;
            return true;
        }
        if (state.celula[i].presaux <= kMarchMinimumPressure ||
            (state.arq.usaTabela == 1 && (state.arq.tabent.pmin - state.celula[i].presaux) > (*state.vg1dSP).localtiny)) {
            abortValue = -kSteadyMarchLimit;
            return true;
        }
        refreshUpstreamProductionPeriphery(state, i); // update of the left boundary pressure,
        // if there is an ESP or a pressure increment
        if (state.arq.flashCompleto != 2)
            advanceSteadyMass(state, dependencies, i); // checks whether the previous cell has a source, and so updates
        // the mass flow rates at the left boundary and the fluid properties,
        // gas density, GOR, API, BSW, beta
        else
            advanceCompositionalSteadyMass(state, dependencies, i);

        if (state.arq.acopColAnulPermForte == 0 || state.arq.lingas == 0 || state.monitConvPerm > 0.3)
            thermal::advanceSteadyTemperature(dependencies.thermal, i, 0); // advances the temperature from cell i-1 to cell i
        // checks whether the temperature went out of bounds
        // when working with a PVTSim table
        if (state.arq.usaTabela == 1 && (state.celula[i].temp - state.arq.tabent.tmin) < (*state.vg1dSP).localtiny)
            state.celula[i].temp = state.arq.tabent.tmin;
        thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i); // just updates the left and right temperature fields
        advanceDownstreamSteadyPressure(state, i, 0); // advances the pressure from the left boundary of cell i to
        // its cell centre
        // checks whether something went wrong in this pressure advance to the centre of the
        // cell
        if (state.arq.usaTabela == 1 && (state.arq.tabent.pmax - state.celula[i].pres) < (*state.vg1dSP).localtiny) {
            abortValue = kSteadyMarchLimit;
            return true;
        }
        if (state.celula[i].pres <= kMarchMinimumPressure ||
            (state.arq.usaTabela == 1 && (state.arq.tabent.pmin - state.celula[i].pres) > (*state.vg1dSP).localtiny)) {
            abortValue = -kSteadyMarchLimit;
            return true;
        }
        refreshDownstreamProductionPeriphery(state, i); // just updates the fields that hold the pressures
        // of the cells to the left and right
        for (int j = 0; j < state.arq.nvalvgas; j++) { // re-evaluates the gas-lift valve flow rate, when
            // the cell has one.

            if (state.posicVGLP[j] == i) {
                int k = state.posicVGLG[j];
                gaslift::computeSteadyGasFlowRate(dependencies.gasLift, dependencies.thermal, k);
            }
        }
        if (state.arq.tipoFluido == 0)
            advanceSteadyMassTransfer(state, i - 1);
        else
            advanceSteadyGasMassTransfer(state, i - 1); // with a PVTSim table, computes the
        // interphase mass transfer rate for the
        // latent heat in the energy equation
        if (state.arq.ordperm > 1) { // second-order correction
            double D0presaux = state.celula[i].presaux - state.celula[i - 1].pres;
            double D0pres = state.celula[i].pres - state.celula[i].presaux;
            double D0temp = state.celula[i].temp - state.celula[i - 1].temp;
            advanceUpstreamSteadyPressure(state, i, 1);
            refreshUpstreamProductionPeriphery(state, i);
            advanceSteadyMass(state, dependencies, i);
            thermal::advanceSteadyTemperature(dependencies.thermal, i, 1);
            if (isnan(state.celula[i].temp)) {
                if (state.arq.transiente == 0 && state.arq.AP == 0)
                    // in this case the simulation ends: there is no transient
                    // to run next and this is not a network
                    NumError(
                        "Temperatrura na linha de producao com valor NaN em marchaProdPerm1");
                else {
                    // only shows a warning
                    cout << "#################PERMANENTE FALHOU EM SUA CONVERGENCIA##############################" << endl;
                    // if in a network iteration, after the first iteration
                    if ((*state.vg1dSP).iterRede > 0) {
                        abortValue = -kSteadyConvergenceFailure;
                        return true;
                    }
                    // if a transient simulation follows, or this is the first network iteration
                    else {
                        abortValue = kSteadyConvergenceFailure;
                        return true;
                    }
                }
            }
            advanceDownstreamSteadyPressure(state, i, 1);
            state.celula[i].pres = 0.5 * (state.celula[i].presaux + D0pres + state.celula[i].pres);
            state.celula[i].presaux = 0.5 * (state.celula[i - 1].pres + D0presaux + state.celula[i].presaux);
            state.celula[i].temp = 0.5 * (state.celula[i - 1].temp + D0temp + state.celula[i].temp);
            refreshDownstreamProductionPeriphery(state, i);
            refreshUpstreamProductionPeriphery(state, i);
            thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
            advanceSteadyMass(state, dependencies, i);
            if (state.arq.tipoFluido == 0)
                advanceSteadyMassTransfer(state, i - 1);
            else
                advanceSteadyGasMassTransfer(state, i - 1);
        }

        // once the pressure at the centre of cell i is reached, on the first march iteration
        // checks whether there is a gas-lift valve in i and makes an initial estimate of the gas-lift
        // flow rate (when there is a gas line). Note that this is done only on iteration zero.
        if (state.arq.lingas > 0 && state.arq.nvalvgas > 0 && state.iterperm == 0 && state.monitConvPerm > 0.1)
            gaslift::initializeSteadyValveGasFlowRate(dependencies.gasLift, i);
        i++;

        if (isnan(state.celula[i - 1].pres) || isnan(state.celula[i - 1].temp) || isnan(state.celula[i - 1].alf)) {
            abortValue = kSteadyMarchLimit;
            return true;
        }

        // checks whether the cell-centre pressure went above
        // the static pressure of an IPR, if any
        if (state.celula[i - 1].pres <= kMarchMinimumPressure ||
            (state.arq.usaTabela == 1 && (state.arq.tabent.pmin - state.celula[i - 1].pres) > (*state.vg1dSP).localtiny)) {
            abortValue = -kSteadyMarchLimit;
            return true;
        } else if ((state.celula[i - 1].acsr.tipo == kAccessoryInflowPerformance &&
                    ((state.celula[i - 1].acsr.ipr.Pres - state.celula[i - 1].pres) < (*state.vg1dSP).localtiny) && i == 1)) {
            abortValue = kSteadyMarchLimit;
            return true;
        }
    }
    return false;
}

bool advanceReverseProductionCells(const SteadyStateState &state, const SteadyDependencies &dependencies, double pchute, int &i, double &abortValue) {
    while (i <= state.ncel && state.celula[i - 1].pres >= kMarchMinimumPressure && fabs(pchute - state.celula[0].pres) < (*state.vg1dSP).localtiny) {

        advanceUpstreamSteadyPressure(state, i, 0); // march step to get the pressure at the left boundary
        // of cell i
        // checks whether something went wrong:
        if (state.arq.usaTabela == 1 && (state.arq.tabent.pmax - state.celula[i].presaux) < (*state.vg1dSP).localtiny)
            {
                abortValue = kSteadyMarchLimit;
                return true;
            }
        if (state.celula[i].presaux <= kMarchMinimumPressure ||
            (state.arq.usaTabela == 1 && (state.arq.tabent.pmin - state.celula[i].presaux) > (*state.vg1dSP).localtiny)) {
            {
                abortValue = -kSteadyMarchLimit;
                return true;
            }
        }
        refreshUpstreamProductionPeriphery(state, i); // update of the left boundary pressure,
        // if there is an ESP or a pressure increment
        if (state.arq.flashCompleto != 2)
            advanceSteadyMass(state, dependencies, i); // checks whether the previous cell has a source, and so updates
        // the mass flow rates at the left boundary and the fluid properties,
        // gas density, GOR, API, BSW, beta
        else
            advanceCompositionalSteadyMass(state, dependencies, i);
        // checks whether the temperature went out of bounds
        // when working with a PVTSim table
        if (isnan(state.celula[i].temp))
            NumError("Temperatrura na linha de producao com valor NaN");
        if (state.arq.usaTabela == 1 && (state.celula[i].temp - state.arq.tabent.tmin) < (*state.vg1dSP).localtiny)
            state.celula[i].temp = state.arq.tabent.tmin;
        thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i); // just updates the left and right temperature fields
        advanceDownstreamSteadyPressure(state, i, 0); // advances the pressure from the left boundary of cell i to
        // its cell centre
        // checks whether something went wrong in this pressure advance to the centre of the
        // cell
        if (state.arq.usaTabela == 1 && (state.arq.tabent.pmax - state.celula[i].pres) < (*state.vg1dSP).localtiny) {
            {
                abortValue = kSteadyMarchLimit;
                return true;
            }
        }
        if (state.celula[i].pres <= kMarchMinimumPressure ||
            (state.arq.usaTabela == 1 && (state.arq.tabent.pmin - state.celula[i].pres) > (*state.vg1dSP).localtiny)) {
            {
                abortValue = -kSteadyMarchLimit;
                return true;
            }
        }
        refreshDownstreamProductionPeriphery(state, i); // just updates the fields that hold the pressures
        // of the cells to the left and right
        if (state.arq.tipoFluido == 0)
            advanceSteadyMassTransfer(state, i - 1);
        else
            advanceSteadyGasMassTransfer(state, i - 1); // with a PVTSim table, computes the
        // interphase mass transfer rate for the
        // latent heat in the energy equation
        if (state.arq.ordperm > 1) { // second-order correction
            double D0presaux = state.celula[i].presaux - state.celula[i - 1].pres;
            double D0pres = state.celula[i].pres - state.celula[i].presaux;
            double D0temp = state.celula[i].temp - state.celula[i - 1].temp;
            advanceUpstreamSteadyPressure(state, i, 1);
            refreshUpstreamProductionPeriphery(state, i);
            advanceSteadyMass(state, dependencies, i);
            advanceDownstreamSteadyPressure(state, i, 1);
            state.celula[i].pres = 0.5 * (state.celula[i].presaux + D0pres + state.celula[i].pres);
            state.celula[i].presaux = 0.5 * (state.celula[i - 1].pres + D0presaux + state.celula[i].presaux);
            state.celula[i].temp = 0.5 * (state.celula[i - 1].temp + D0temp + state.celula[i].temp);
            refreshDownstreamProductionPeriphery(state, i);
            refreshUpstreamProductionPeriphery(state, i);
            thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
            advanceSteadyMass(state, dependencies, i);
            if (state.arq.tipoFluido == 0)
                advanceSteadyMassTransfer(state, i - 1);
            else
                advanceSteadyGasMassTransfer(state, i - 1);
        }

        i++;

        if (state.celula[i - 1].pres <= kMarchMinimumPressure ||
            (state.arq.usaTabela == 1 && (state.arq.tabent.pmin - state.celula[i - 1].pres) > (*state.vg1dSP).localtiny)) {
            {
                abortValue = -kSteadyMarchLimit;
                return true;
            }
        }
    }
    return false;
}

bool advanceProductionCellsSecondary(const SteadyStateState &state, const SteadyDependencies &dependencies, double pchute, int &i, double &abortValue) {
    while (i <= state.ncel && state.celula[i - 1].pres >= kMarchMinimumPressure && fabs(pchute - state.celula[0].pres) < (*state.vg1dSP).localtiny) {

        advanceUpstreamSteadyPressure(state, i, 0); // march step to get the pressure at the left boundary
        // of cell i
        // checks whether something went wrong:
        if (state.arq.usaTabela == 1 && (state.arq.tabent.pmax - state.celula[i].presaux) < (*state.vg1dSP).localtiny)
            {
                abortValue = kSteadyMarchLimit;
                return true;
            }
        refreshUpstreamProductionPeriphery(state, i); // update of the left boundary pressure,
        // if there is an ESP or a pressure increment
        if (state.arq.flashCompleto != 2)
            advanceSteadyMass(state, dependencies, i); // checks whether the previous cell has a source, and so updates
        // the mass flow rates at the left boundary and the fluid properties,
        // gas density, GOR, API, BSW, beta
        else
            advanceCompositionalSteadyMass(state, dependencies, i);

        if (state.arq.acopColAnulPermForte == 0 || state.arq.lingas == 0 || state.monitConvPerm > 0.3)
            thermal::advanceSteadyTemperature(dependencies.thermal, i, 0); // advances the temperature from cell i-1 to cell i
        // checks whether the temperature went out of bounds
        // when working with a PVTSim table
        if (isnan(state.celula[i].temp)) {
            if (state.arq.transiente == 0 && state.arq.AP == 0)
                // in this case the simulation ends: there is no transient
                // to run next and this is not a network
                NumError(
                    "Temperatrura na linha de producao com valor NaN em marchaProdPerm2");
            else {
                // only shows a warning
                cout << "#################PERMANENTE FALHOU EM SUA CONVERGENCIA##############################" << endl;
                // if in a network iteration, after the first iteration
                if ((*state.vg1dSP).iterRede > 0)
                    {
                        abortValue = -kSteadyConvergenceFailure;
                        return true;
                    }
                // if a transient simulation follows, or this is the first network iteration
                else
                    {
                        abortValue = kSteadyConvergenceFailure;
                        return true;
                    }
            }
        }
        if (state.arq.usaTabela == 1 && (state.celula[i].temp - state.arq.tabent.tmin) < (*state.vg1dSP).localtiny)
            state.celula[i].temp = state.arq.tabent.tmin;
        thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i); // just updates the left and right temperature fields
        advanceDownstreamSteadyPressure(state, i, 0); // advances the pressure from the left boundary of cell i to
        // its cell centre
        // checks whether something went wrong in this pressure advance to the centre of the
        // cell
        if (state.arq.usaTabela == 1 && (state.arq.tabent.pmax - state.celula[i].pres) < (*state.vg1dSP).localtiny)
            {
                abortValue = kSteadyMarchLimit;
                return true;
            }
        refreshDownstreamProductionPeriphery(state, i); // just updates the fields that hold the pressures
        // of the cells to the left and right
        for (int j = 0; j < state.arq.nvalvgas; j++) { // re-evaluates the gas-lift valve flow rate, when
            // the cell has one.

            if (state.posicVGLP[j] == i) {
                int k = state.posicVGLG[j];
                gaslift::computeSteadyGasFlowRate(dependencies.gasLift, dependencies.thermal, k);
            }
        }
        if (state.arq.tipoFluido == 0)
            advanceSteadyMassTransfer(state, i - 1);
        else
            advanceSteadyGasMassTransfer(state, i - 1); // with a PVTSim table, computes the
        // interphase mass transfer rate for the
        // latent heat in the energy equation
        if (state.arq.ordperm > 1) { // second-order correction
            double D0presaux = state.celula[i].presaux - state.celula[i - 1].pres;
            double D0pres = state.celula[i].pres - state.celula[i].presaux;
            double D0temp = state.celula[i].temp - state.celula[i - 1].temp;
            advanceUpstreamSteadyPressure(state, i, 1);
            refreshUpstreamProductionPeriphery(state, i);
            advanceSteadyMass(state, dependencies, i);
            thermal::advanceSteadyTemperature(dependencies.thermal, i, 1);
            advanceDownstreamSteadyPressure(state, i, 1);
            state.celula[i].pres = 0.5 * (state.celula[i].presaux + D0pres + state.celula[i].pres);
            state.celula[i].presaux = 0.5 * (state.celula[i - 1].pres + D0presaux + state.celula[i].presaux);
            state.celula[i].temp = 0.5 * (state.celula[i - 1].temp + D0temp + state.celula[i].temp);
            refreshDownstreamProductionPeriphery(state, i);
            refreshUpstreamProductionPeriphery(state, i);
            thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
            advanceSteadyMass(state, dependencies, i);
            if (state.arq.tipoFluido == 0)
                advanceSteadyMassTransfer(state, i - 1);
            else
                advanceSteadyGasMassTransfer(state, i - 1);
        }
        // once the pressure at the centre of cell i is reached, on the first march iteration
        // checks whether there is a gas-lift valve in i and makes an initial estimate of the gas-lift
        // flow rate (when there is a gas line). Note that this is done only on iteration zero.
        if (state.arq.lingas > 0 && state.arq.nvalvgas > 0 && state.iterperm == 0 && state.monitConvPerm > 0.1)
            gaslift::initializeSteadyValveGasFlowRate(dependencies.gasLift, i);
        i++;
        // checks whether the cell-centre pressure went above
        // the static pressure of an IPR, if any, or fell too low
        if (state.celula[i - 1].pres <= kMarchMinimumPressure ||
            (state.arq.usaTabela == 1 && (state.arq.tabent.pmin - state.celula[i - 1].pres) > (*state.vg1dSP).localtiny))
            {
                abortValue = -kSteadyMarchLimit;
                return true;
            }
        else if (state.celula[i - 1].acsr.tipo == kAccessoryInflowPerformance && ((state.celula[i - 1].acsr.ipr.Pres - state.celula[i - 1].pres) < 1e-15 && i == 1))
            {
                abortValue = kSteadyMarchLimit;
                return true;
            }
        else if (state.celula[i - 1].acsr.tipo == kAccessoryRadialPorous && ((state.celula[i - 1].acsr.radialPoro.pRes[0] - state.celula[i - 1].pres) < 1e-15 && i == 1))
            {
                abortValue = kSteadyMarchLimit;
                return true;
            }
        else if (state.celula[i - 1].acsr.tipo == kAccessoryPorous2D && ((state.celula[i - 1].acsr.poroso2D.dados.pRes - state.celula[i - 1].pres) < 1e-15 && i == 1))
            {
                abortValue = kSteadyMarchLimit;
                return true;
            }
        else if (state.arq.usaTabela == 1) {
            if ((state.arq.tabent.pmax - state.celula[i - 1].pres) < (*state.vg1dSP).localtiny)
                {
                    abortValue = kSteadyMarchLimit;
                    return true;
                }
        }
    }
    return false;
}

double surfaceChokeMassFlowRate(const SteadyStateState &state, const thermal::ThermalState &thermalState) {
    double maxSup;
    if (state.derivaAnel != 0 && state.celula[state.ncel].pres > state.pGSup) { // for the gas-lift ring, the flow rate at the end must be zero
        double tESup = state.celula[state.ncel].temp;
        double alfSup = state.celula[state.ncel].alf;
        double betSup = state.celula[state.ncel].bet;

        double masentrada = state.celula[state.ncel - 1].MR;
        double massgas = state.celula[state.ncel - 1].MR - state.celula[state.ncel - 1].MliqiniR;

        double tit;
        state.presfim = state.celula[state.ncel].pres;
        state.celula[state.ncel].flui.MasEspLiq(state.celula[state.ncel].pres, state.celula[state.ncel].temp);
        tit = fabs(massgas / masentrada);

        double masChk;

        double ypres = state.pGSup / state.presfim;
        masChk = state.chokeSup.vazmassSachd(ypres, state.presfim, tESup, alfSup, betSup, tit, state.celula[state.ncel - 1].flui,
                                       state.celula[state.ncel - 1].fluicol);
        maxSup = state.chokeSup.vazmaxSachd(state.presfim, tESup, alfSup, betSup, tit, state.celula[state.ncel - 1].flui, state.celula[state.ncel - 1].fluicol);
        if (fabs(ypres) > fabs(state.chokeSup.razpres))
            maxSup = masChk;
        // maxSup is the total flow rate through the choke

        if (state.chokeSup.AreaGarg > (1e-3) * state.celula[state.ncel - 1].duto.area && ypres < 1.) {
            state.arq.valTempChokeJus = thermal::surfaceChokeOutletTemperature(thermalState);
        }

    } else {
        maxSup = 0.;
        state.arq.valTempChokeJus = state.celula[state.ncel].temp;
    }

    return maxSup;
}

void seedFirstCellFromFlowRateGuess(const SteadyStateState &state, double mchute, double &alfini, double &betini) {
    if (state.celula[0].acsr.tipo == kAccessoryGasInjection) {
        state.celula[0].temp = state.celula[0].acsr.injg.temp;
        if (state.arq.flashCompleto == 2) {
            if (state.arq.tabelaDinamica == 0)
                state.celula[0].flui.atualizaPropComp(state.celula[0].pres, state.celula[0].temp);
            state.celula[0].acsr.injg.FluidoPro.atualizaPropComp(state.celula[0].pres, state.celula[0].temp, -1, NULL, NULL, state.celula[0].acsr.injg.seco);
        }
        state.celula[0].acsr.injg.QGas = mchute;
    } else if (state.celula[0].acsr.tipo == kAccessoryLiquidInjection) {
        state.celula[0].temp = state.celula[0].acsr.injl.temp;
        if (state.arq.flashCompleto == 2) {
            if (state.arq.tabelaDinamica == 0)
                state.celula[0].flui.atualizaPropComp(state.celula[0].pres, state.celula[0].temp);
            state.celula[0].acsr.injl.FluidoPro.atualizaPropComp(state.celula[0].pres, state.celula[0].temp);
        }
        state.celula[0].acsr.injl.QLiq = mchute;
    }

    if (state.celula[0].acsr.tipo == kAccessoryGasInjection) {
        if (state.celula[0].acsr.injg.seco == 1) {
            alfini = 1.;
            betini = 0.;
        } else {
            double masgas = state.celula[0].acsr.injg.VMas(state.celula[0].pres, state.celula[0].temp);
            double tit;
            if (state.arq.flashCompleto != 2)
                tit = state.celula[0].acsr.injg.FluidoPro.FracMassHidra(1., 20.);
            else
                tit = state.celula[0].acsr.injg.FluidoPro.dStockTankVaporMassFraction;
            double masT = masgas / tit;
            tit = state.celula[0].acsr.injg.FluidoPro.FracMassHidra(state.celula[0].pres, state.celula[0].temp);
            double qgas = masT * tit /
                          state.celula[0].acsr.injg.FluidoPro.MasEspGas(state.celula[0].pres, state.celula[0].temp);
            double qliq = masT * (1. - tit) /
                          state.celula[0].acsr.injg.FluidoPro.MasEspLiq(state.celula[0].pres, state.celula[0].temp);
            double qcomp = state.celula[0].acsr.injg.razCompGas *
                           state.celula[0].acsr.injg.QGas * state.celula[0].acsr.injg.fluidocol.MasEspFlu(1., 20.) /
                           state.celula[0].acsr.injg.fluidocol.MasEspFlu(state.celula[0].pres, state.celula[0].temp);
            qcomp /= units::kSecondsPerDay;
            alfini = qgas / (qliq + qcomp + qgas);
            if ((fabs(qcomp) + fabs(qliq)) > 1e-15)
                betini = fabs(qcomp) / (fabs(qcomp) + fabs(qliq));
            else
                betini = 0.;
        }
    } else if (state.celula[0].acsr.tipo == kAccessoryLiquidInjection) {
        double qgas = state.celula[0].acsr.injl.QLiq * (1 - state.celula[0].acsr.injl.bet) *
                      (1. - state.celula[0].acsr.injl.FluidoPro.BSW) *
                      (state.celula[0].acsr.injl.FluidoPro.RGO -
                       state.celula[0].acsr.injl.FluidoPro.rDgD * state.celula[0].acsr.injl.FluidoPro.RS(state.celula[0].pres, state.celula[0].temp) * 6.29 / 35.31467) *
                      state.celula[0].acsr.injl.FluidoPro.Deng * kAirDensityAtStandardConditions / state.celula[0].acsr.injl.FluidoPro.MasEspGas(state.celula[0].pres, state.celula[0].temp);
        double qliq = state.celula[0].acsr.injl.QLiq * (1 - state.celula[0].acsr.injl.bet) *
                          (1. - state.celula[0].acsr.injl.FluidoPro.BSW) * state.celula[0].acsr.injl.FluidoPro.BOFunc(state.celula[0].pres, state.celula[0].temp) +
                      state.celula[0].acsr.injl.QLiq * (1 - state.celula[0].acsr.injl.bet) *
                          state.celula[0].acsr.injl.FluidoPro.BSW * state.celula[0].acsr.injl.FluidoPro.BAFunc(state.celula[0].pres, state.celula[0].temp) +
                      state.celula[0].acsr.injl.QLiq * state.celula[0].acsr.injl.bet;
        alfini = qgas / (qliq + qgas);
        betini = state.celula[0].acsr.injl.bet;
    }
}

void advanceProductionCellsPressureToPressureSecondary(const SteadyStateState &state, const SteadyDependencies &dependencies, int &i) {
    while (i <= state.ncel && state.celula[i - 1].pres >= 1.) {

        advanceUpstreamSteadyPressure(state, i, 0);
        refreshUpstreamProductionPeriphery(state, i);
        if (state.arq.flashCompleto != 2)
            advanceSteadyMass(state, dependencies, i);
        else
            advanceCompositionalSteadyMass(state, dependencies, i);
        thermal::advanceSteadyTemperature(dependencies.thermal, i, 0);
        if (isnan(state.celula[i].temp))
            NumError("Temperatrura na linha de producao com valor NaN");
        if (state.arq.usaTabela == 1 && (state.celula[i].temp - state.arq.tabent.tmin) < (*state.vg1dSP).localtiny)
            state.celula[i].temp = state.arq.tabent.tmin;
        thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
        advanceDownstreamSteadyPressure(state, i, 0);
        refreshDownstreamProductionPeriphery(state, i);
        if (state.arq.tipoFluido == 0)
            advanceSteadyMassTransfer(state, i - 1);
        else
            advanceSteadyGasMassTransfer(state, i - 1);
        if (state.arq.ordperm > 1) {
            double D0presaux = state.celula[i].presaux - state.celula[i - 1].pres;
            double D0pres = state.celula[i].pres - state.celula[i].presaux;
            double D0temp = state.celula[i].temp - state.celula[i - 1].temp;
            advanceUpstreamSteadyPressure(state, i, 1);
            refreshUpstreamProductionPeriphery(state, i);
            advanceSteadyMass(state, dependencies, i);
            thermal::advanceSteadyTemperature(dependencies.thermal, i, 1);
            advanceDownstreamSteadyPressure(state, i, 1);
            state.celula[i].pres = 0.5 * (state.celula[i].presaux + D0pres + state.celula[i].pres);
            state.celula[i].presaux = 0.5 * (state.celula[i - 1].pres + D0presaux + state.celula[i].presaux);
            state.celula[i].temp = 0.5 * (state.celula[i - 1].temp + D0temp + state.celula[i].temp);
            refreshDownstreamProductionPeriphery(state, i);
            refreshUpstreamProductionPeriphery(state, i);
            thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
            advanceSteadyMass(state, dependencies, i);
            if (state.arq.tipoFluido == 0)
                advanceSteadyMassTransfer(state, i - 1);
            else
                advanceSteadyGasMassTransfer(state, i - 1);
        }

        i++;
    }
}

}  // namespace


void advanceReverseSteadyMass(const SteadyStateState &state, const SteadyDependencies &dependencies, int i) {
    ProFlu fluF;
    double trF = 0.;
    if (i == 1) {
        sources::renewSourceTerms(dependencies.sources, i - 1); // checks whether the cell has a source and computes the
        // mass flow rates of produced liquid (oil+water), gas and complementary liquid
        // relation between the source at the left and at the right of a cell:
        state.celula[i].fontemassLL = state.celula[i - 1].fontemassLR;
        state.celula[i].fontemassCL = state.celula[i - 1].fontemassCR;
        state.celula[i].fontemassGL = state.celula[i - 1].fontemassGR;

        state.celula[i].MC = state.celula[i - 1].fontemassLR + state.celula[i - 1].fontemassCR + state.celula[i - 1].fontemassGR;

        state.celula[i - 1].MR = state.celula[i].MC;
        if (i < state.ncel)
            state.celula[i + 1].ML = state.celula[i].MC;
        state.celula[i - 1].MRini = state.celula[i - 1].MR;
        state.celula[i].MComp = state.celula[i - 1].MComp + state.celula[i - 1].fontemassCR;

        if (state.celula[i - 1].acsr.tipo == kAccessoryGasInjection) {
            fluF = state.celula[i - 1].acsr.injg.FluidoPro;
            trF = state.celula[i - 1].acsr.injg.fluidocol.TR;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryLiquidInjection) {
            fluF = state.celula[i - 1].acsr.injl.FluidoPro;
            trF = state.celula[i - 1].acsr.injl.fluidocol.TR;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryInflowPerformance) {
            fluF = state.celula[i - 1].acsr.ipr.FluidoPro;
            trF = 0.;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryRadialPorous) {
            fluF = state.celula[i - 1].acsr.radialPoro.flup;
            trF = 0.;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryPorous2D) {
            fluF = state.celula[i - 1].acsr.poroso2D.dados.flup;
            trF = 0.;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryMultipleSource) {
            fluF = state.celula[i - 1].acsr.injm.FluidoPro;
            trF = state.celula[i - 1].acsr.injm.fluidocol.TR;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryLeak && state.celula[i - 1].acsr.fontechk.abertura > 1e-6) {
            if (state.celula[i - 1].acsr.fontechk.presT > state.celula[i - 1].acsr.fontechk.pamb) {
                fluF = state.celula[i - 1].acsr.fontechk.fluidoP;
            } else {
                fluF = state.celula[i - 1].acsr.fontechk.fluidoPamb;
            }
        }
        state.celula[i].flui = fluF;
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    } else {
        state.celula[i - 1].fontemassLR = 0.;
        state.celula[i - 1].fontemassCR = 0.;
        state.celula[i - 1].fontemassGR = 0.;

        state.celula[i].fontemassLL = state.celula[i - 1].fontemassLR;
        state.celula[i].fontemassCL = state.celula[i - 1].fontemassCR;
        state.celula[i].fontemassGL = state.celula[i - 1].fontemassGR;

        state.celula[i].MC = state.celula[i - 1].MC;

        state.celula[i - 1].MR = state.celula[i].MC;
        if (i < state.ncel)
            state.celula[i + 1].ML = state.celula[i].MC;
        state.celula[i - 1].MRini = state.celula[i - 1].MR;

        state.celula[i].MComp = state.celula[i - 1].MComp;

        state.celula[i].flui = state.celula[i - 1].flui;
        state.celula[i].flui.RenovaFluido();
        fluidtracking::correctGasSpecificGravity(state.celula, state.arq, state.iterperm, i);
    }
    if (i == 0) {
        if (state.celula[0].acsr.tipo == kAccessoryRadialPorous)
            state.celula[0].flui.BSW = state.celula[0].acsr.radialPoro.flup.BSW;
        else if (state.celula[0].acsr.tipo == kAccessoryPorous2D)
            state.celula[0].flui.BSW = state.celula[0].acsr.poroso2D.dados.transfer.BSW;
    }

    double tmed;
    // temperature at the boundary between cells i-1 and i: from the second iteration on, one could
    // use the temperature of cell i, already computed, but this can complicate
    // convergence; it is safer to keep the criterion in every iteration, so the temperature at the
    // boundary is taken equal to the temperature of cell i-1
    if (state.iterperm != 0 && state.arq.AceleraConvergPerm == 0)
        tmed = (state.celula[i].dx * state.celula[i].temp + state.celula[i].dxR * state.celula[i].tempR) / (state.celula[i].dx + state.celula[i].dxR);
    else
        tmed = state.celula[i - 1].temp;

    double pmed = state.celula[i].presaux;

    state.celula[i].rpCi = state.celula[i].flui.MasEspLiq(pmed, tmed);
    state.celula[i].rcCi = state.celula[i].fluicol.MasEspFlu(pmed, tmed);
    state.celula[i].rgCi = state.celula[i].flui.MasEspGas(pmed, tmed);

    double MasCarb = state.celula[i].MC - state.celula[i].MComp;
    double MasGas = MasCarb * state.celula[i].flui.FracMassHidra(state.celula[i].presaux, tmed);
    double MasLiqProd = MasCarb - MasGas;
    double boI;
    double baI;
    if (state.celula[i].flui.RGO < 1e6)
        boI = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
    else
        boI = 1.;
    baI = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
    double fwI = state.celula[i].flui.BSW * baI / (boI + baI * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boI);
    double qo = MasLiqProd * (1 - state.celula[i - 1].FW) / state.celula[i].rpCi;
    double qw;
    if (fwI < (1 - (*state.vg1dSP).localtiny))
        qw = fwI * qo / (1 - fwI);
    else
        qw = MasLiqProd / state.celula[i].flui.MasEspAgua(pmed, tmed);
    double qc;
    qc = state.celula[i].MComp / state.celula[i].rcCi;

    state.celula[i].bet = qc / (qo + qw + qc);

    state.celula[i].Mliqini = MasLiqProd;
    state.celula[i - 1].MliqiniR = state.celula[i].Mliqini;
    if (i < state.ncel)
        state.celula[i + 1].MliqiniL = state.celula[i].Mliqini;

    double rhol = (1 - state.celula[i].bet) * state.celula[i].rpCi + state.celula[i].bet * state.celula[i].rcCi;
    double rhog = state.celula[i].rgCi;
    // volumetric flow rates:
    state.celula[i].QL = state.celula[i].Mliqini / rhol;
    if (i < state.ncel)
        state.celula[i + 1].QLL = state.celula[i].QL;
    state.celula[i - 1].QLR = state.celula[i].QL;
    state.celula[i].QG = (state.celula[i].MC - state.celula[i].Mliqini) / rhog;

    // maximum and minimum temperatures for a possible re-evaluation of the
    // ASTM method when fluids mix and the dead-oil viscosity model, if it is
    // the ASTM one working with a pair of temperatures, is to be updated
    double tL;
    if (state.arq.flashCompleto == 1 && (state.arq.tabent.tmin - 0) > (*state.vg1dSP).localtiny)
        tL = state.arq.tabent.tmin + 0.1;
    else
        tL = 0.;
    double tH;
    if (state.arq.flashCompleto == 1 && (70 - state.arq.tabent.tmax) < (*state.vg1dSP).localtiny)
        tH = state.arq.tabent.tmax - 0.1;
    else
        tH = 70.;
    double bo;
    double ba;
    double rs;
    // computes RS, Bo and Ba in the cell before cell i
    if (state.celula[i - 1].flui.RGO < 1e7) {
        rs = state.celula[i - 1].flui.RS(state.celula[i - 1].pres, state.celula[i - 1].temp);
        bo = state.celula[i - 1].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp, rs);
        ba = state.celula[i - 1].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        rs = rs * 6.29 / 35.31467;
    } else {
        bo = 1;
        rs = 0;
        ba = 0.;
    }
    // in-situ BSW of the previous cell (in the march, cell i)
    state.celula[i - 1].FW = state.celula[i - 1].flui.BSW * ba / (bo + ba * state.celula[i - 1].flui.BSW - state.celula[i - 1].flui.BSW * bo);
    state.celula[i - 1].FWini = state.celula[i - 1].FW;
    // Volume fractions:
    applyReverseSteadyPhaseFractions(state, dependencies, i, rhol, rhog);

    if (fabs(state.celula[i].QL) > 1e-15 && fabs(state.celula[i].MComp) > 1e-15) {
        double hol0 = 1. - state.celula[i - 1].alf;
        double hol1 = 1. - state.celula[i].alf;
        state.celula[i].fluicol.TR = (state.celula[i - 1].fluicol.TR * state.celula[i - 1].MComp + state.celula[i - 1].fontemassCR * trF) / state.celula[i].MComp;
        state.celula[i].fluicol.TR = state.celula[i].fluicol.TR + (0.5 * state.celula[i - 1].duto.area * state.celula[i - 1].dx * hol0 +
                                                       0.5 * state.celula[i].duto.area * state.celula[i].dx * hol1) /
                                                          state.celula[i].QL;
    } else
        state.celula[i].fluicol.TR = 0.;
}

void advanceReverseCompositionalSteadyMass(const SteadyStateState &state, const SteadyDependencies &dependencies, int i) {
    ProFlu fluF;
    double trF = 0.;
    if (i == 1) {
        sources::renewSourceTerms(dependencies.sources, i - 1); // checks whether the cell has a source and computes the
        // mass flow rates of produced liquid (oil+water), gas and complementary liquid
        // relation between the source at the left and at the right of a cell:
        state.celula[i].fontemassLL = state.celula[i - 1].fontemassLR;
        state.celula[i].fontemassCL = state.celula[i - 1].fontemassCR;
        state.celula[i].fontemassGL = state.celula[i - 1].fontemassGR;

        state.celula[i].MC = state.celula[i - 1].fontemassLR + state.celula[i - 1].fontemassCR + state.celula[i - 1].fontemassGR;

        state.celula[i - 1].MR = state.celula[i].MC;
        if (i < state.ncel)
            state.celula[i + 1].ML = state.celula[i].MC;
        state.celula[i - 1].MRini = state.celula[i - 1].MR;
        state.celula[i].MComp = state.celula[i - 1].MComp + state.celula[i - 1].fontemassCR;

        if (state.celula[i - 1].acsr.tipo == kAccessoryGasInjection) {
            state.celula[i - 1].acsr.injg.FluidoPro.atualizaPropComp(state.celula[i].pres, state.celula[i].temp, -1, NULL, NULL, state.arq.pocinjec);
            fluF = state.celula[i - 1].acsr.injg.FluidoPro;
            trF = state.celula[i - 1].acsr.injg.fluidocol.TR;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryLiquidInjection) {
            state.celula[i - 1].acsr.injl.FluidoPro.atualizaPropComp(state.celula[i].pres, state.celula[i].temp, -1, NULL, NULL, state.arq.pocinjec);
            fluF = state.celula[i - 1].acsr.injl.FluidoPro;
            trF = state.celula[i - 1].acsr.injl.fluidocol.TR;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryInflowPerformance) {
            state.celula[i - 1].acsr.ipr.FluidoPro.atualizaPropComp(state.celula[i].pres, state.celula[i].temp, -1, NULL, NULL, state.arq.pocinjec);
            fluF = state.celula[i - 1].acsr.ipr.FluidoPro;
            trF = 0.;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryMultipleSource) {
            state.celula[i - 1].acsr.injm.FluidoPro.atualizaPropComp(state.celula[i].pres, state.celula[i].temp, -1, NULL, NULL, state.arq.pocinjec);
            fluF = state.celula[i - 1].acsr.injm.FluidoPro;
            trF = state.celula[i - 1].acsr.injm.fluidocol.TR;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryLeak && state.celula[i - 1].acsr.fontechk.abertura > 1e-6) {
            state.celula[i - 1].acsr.fontechk.fluidoP.atualizaPropComp(state.celula[i].pres, state.celula[i].temp, -1, NULL, NULL, state.arq.pocinjec);
            state.celula[i - 1].acsr.fontechk.fluidoPamb.atualizaPropComp(state.celula[i].pres, state.celula[i].temp, -1, NULL, NULL, state.arq.pocinjec);
            if (state.celula[i - 1].acsr.fontechk.presT > state.celula[i - 1].acsr.fontechk.pamb) {
                fluF = state.celula[i - 1].acsr.fontechk.fluidoP;
            } else {
                fluF = state.celula[i - 1].acsr.fontechk.fluidoPamb;
            }
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryRadialPorous) {
            state.celula[i - 1].acsr.radialPoro.flup.atualizaPropComp(state.celula[i].pres, state.celula[i].temp, -1, NULL, NULL, state.arq.pocinjec);
            fluF = state.celula[i - 1].acsr.radialPoro.flup;
            trF = 0.;
        } else if (state.celula[i - 1].acsr.tipo == kAccessoryPorous2D) {
            state.celula[i - 1].acsr.poroso2D.dados.flup.atualizaPropComp(state.celula[i].pres, state.celula[i].temp, -1, NULL, NULL, state.arq.pocinjec);
            fluF = state.celula[i - 1].acsr.poroso2D.dados.flup;
            trF = 0.;
        }
        state.celula[i].flui = fluF;

    } else {
        state.celula[i - 1].fontemassLR = 0.;
        state.celula[i - 1].fontemassCR = 0.;
        state.celula[i - 1].fontemassGR = 0.;

        state.celula[i].fontemassLL = state.celula[i - 1].fontemassLR;
        state.celula[i].fontemassCL = state.celula[i - 1].fontemassCR;
        state.celula[i].fontemassGL = state.celula[i - 1].fontemassGR;

        state.celula[i].MC = state.celula[i - 1].MC;

        state.celula[i - 1].MR = state.celula[i].MC;
        if (i < state.ncel)
            state.celula[i + 1].ML = state.celula[i].MC;
        state.celula[i - 1].MRini = state.celula[i - 1].MR;

        state.celula[i].MComp = state.celula[i - 1].MComp;

        state.celula[i].flui = state.celula[i - 1].flui;
    }
    if (i == 0) {
        if (state.celula[0].acsr.tipo == kAccessoryRadialPorous)
            state.celula[0].flui.BSW = state.celula[0].acsr.radialPoro.flup.BSW;
        else if (state.celula[0].acsr.tipo == kAccessoryPorous2D)
            state.celula[0].flui.BSW = state.celula[0].acsr.poroso2D.dados.transfer.BSW;
    }

    double tmed;
    // temperature at the boundary between cells i-1 and i: from the second iteration on, one could
    // use the temperature of cell i, already computed, but this can complicate
    // convergence; it is safer to keep the criterion in every iteration, so the temperature at the
    // boundary is taken equal to the temperature of cell i-1
    if (state.iterperm != 0 && state.arq.AceleraConvergPerm == 0)
        tmed = (state.celula[i].dx * state.celula[i].temp + state.celula[i].dxR * state.celula[i].tempR) / (state.celula[i].dx + state.celula[i].dxR);
    else
        tmed = state.celula[i - 1].temp;

    double pmed = state.celula[i].presaux;

    refreshCompositionalFlashFromNeighbour(state, i, pmed, tmed);

    double titulo = state.celula[i].flui.dVaporMassFraction;

    state.celula[i].rpCi = state.celula[i].flui.MasEspLiq(pmed, tmed);
    state.celula[i].rcCi = state.celula[i].fluicol.MasEspFlu(pmed, tmed);
    state.celula[i].rgCi = state.celula[i].flui.MasEspGas(pmed, tmed);

    double MasCarb = state.celula[i].MC - state.celula[i].MComp;
    double MasGas = MasCarb * state.celula[i].flui.FracMassHidra(state.celula[i].presaux, tmed);
    double MasLiqProd = MasCarb - MasGas;
    double boI;
    double baI;
    if (titulo < 1 - 1e-15)
        boI = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed);
    else
        boI = 1.;
    baI = state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed);
    double fwI = state.celula[i].flui.BSW * baI / (boI + baI * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boI);
    double qo = MasLiqProd * (1 - state.celula[i - 1].FW) / state.celula[i].rpCi;
    double qw;
    if (fwI < (1 - (*state.vg1dSP).localtiny))
        qw = fwI * qo / (1 - fwI);
    else
        qw = MasLiqProd / state.celula[i].flui.MasEspAgua(pmed, tmed);
    double qc;
    qc = state.celula[i].MComp / state.celula[i].rcCi;

    state.celula[i].bet = qc / (qo + qw + qc);

    state.celula[i].Mliqini = MasLiqProd;
    state.celula[i - 1].MliqiniR = state.celula[i].Mliqini;
    if (i < state.ncel)
        state.celula[i + 1].MliqiniL = state.celula[i].Mliqini;

    double rhol = (1 - state.celula[i].bet) * state.celula[i].rpCi + state.celula[i].bet * state.celula[i].rcCi;
    double rhog = state.celula[i].rgCi;
    // volumetric flow rates:
    state.celula[i].QL = state.celula[i].Mliqini / rhol;
    if (i < state.ncel)
        state.celula[i + 1].QLL = state.celula[i].QL;
    state.celula[i - 1].QLR = state.celula[i].QL;
    state.celula[i].QG = (state.celula[i].MC - state.celula[i].Mliqini) / rhog;

    // maximum and minimum temperatures for a possible re-evaluation of the
    // ASTM method when fluids mix and the dead-oil viscosity model, if it is
    // the ASTM one working with a pair of temperatures, is to be updated
    double tL;
    if (state.arq.flashCompleto == 1 && (state.arq.tabent.tmin - 0) > (*state.vg1dSP).localtiny)
        tL = state.arq.tabent.tmin + 0.1;
    else
        tL = 0.;
    double tH;
    if (state.arq.flashCompleto == 1 && (70 - state.arq.tabent.tmax) < (*state.vg1dSP).localtiny)
        tH = state.arq.tabent.tmax - 0.1;
    else
        tH = 70.;
    double bo;
    double ba;
    double rs;
    // computes RS, Bo and Ba in the cell before cell i
    if (titulo < 1 - 1e-15) {
        rs = state.celula[i - 1].flui.RS(state.celula[i - 1].pres, state.celula[i - 1].temp);
        bo = state.celula[i - 1].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp, rs);
        ba = state.celula[i - 1].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        rs = rs * 6.29 / 35.31467;
    } else {
        bo = 1;
        rs = 0;
        ba = 0.;
    }
    // in-situ BSW of the previous cell (in the march, cell i)
    state.celula[i - 1].FW = state.celula[i - 1].flui.BSW * ba / (bo + ba * state.celula[i - 1].flui.BSW - state.celula[i - 1].flui.BSW * bo);
    state.celula[i - 1].FWini = state.celula[i - 1].FW;
    // Volume fractions:
    applyReverseSteadyPhaseFractions(state, dependencies, i, rhol, rhog);
    if (fabs(state.celula[i].QL) > 1e-15 && fabs(state.celula[i].MComp) > 1e-15) {
        double hol0 = 1. - state.celula[i - 1].alf;
        double hol1 = 1. - state.celula[i].alf;
        state.celula[i].fluicol.TR = (state.celula[i - 1].fluicol.TR * state.celula[i - 1].MComp + state.celula[i - 1].fontemassCR * trF) / state.celula[i].MComp;
        state.celula[i].fluicol.TR = state.celula[i].fluicol.TR + (0.5 * state.celula[i - 1].duto.area * state.celula[i - 1].dx * hol0 +
                                                       0.5 * state.celula[i].duto.area * state.celula[i].dx * hol1) /
                                                          state.celula[i].QL;
    } else
        state.celula[i].fluicol.TR = state.celula[i - 1].fluicol.TR;
}

void advanceCompositionalSteadyMass(const SteadyStateState &state, const SteadyDependencies &dependencies, int i) {
    SteadySource source;
    source.tit = 0.;
    ProFlu fluF;

    SteadyFace left;
    left.mHidro = 0.;
    source.residenceTime = 0.;

    readCompositionalSourceProperties(state, i, fluF, source);

    sources::renewSourceTerms(dependencies.sources, i - 1); // checks whether the cell has a source and computes the
    // mass flow rates of produced liquid (oil+water), gas and complementary liquid
    // relation between the source at the left and at the right of a cell:
    state.celula[i].fontemassLL = state.celula[i - 1].fontemassLR;
    state.celula[i].fontemassCL = state.celula[i - 1].fontemassCR;
    state.celula[i].fontemassGL = state.celula[i - 1].fontemassGR;
    left.mComp = state.celula[i].MComp = state.celula[i - 1].MComp + state.celula[i - 1].fontemassCR;
    state.celula[i].MC = state.celula[i - 1].MC + state.celula[i - 1].fontemassLR + state.celula[i - 1].fontemassCR + state.celula[i - 1].fontemassGR;
    if (i == 0) {
        if (state.celula[0].acsr.tipo == kAccessoryRadialPorous)
            state.celula[0].flui.BSW = state.celula[0].acsr.radialPoro.flup.BSW;
        else if (state.celula[0].acsr.tipo == kAccessoryPorous2D)
            state.celula[0].flui.BSW = state.celula[0].acsr.poroso2D.dados.transfer.BSW;
    }

    left.fonteMasLiq = state.celula[i].fontemassLL;
    left.fonteMasGas = state.celula[i].fontemassGL;
    left.vazMasLiq = state.celula[i].MliqiniL;
    left.vazMasGas = state.celula[i].ML - state.celula[i].MliqiniL;

    // maximum and minimum temperatures for a possible re-evaluation of the
    // ASTM method when fluids mix and the dead-oil viscosity model, if it is
    // the ASTM one working with a pair of temperatures, is to be updated
    double tL = 0;
    double tH = 70.;

    left.titV = 0.;
    // computes RS, Bo and Ba in the cell before cell i
    if (state.celula[i - 1].flui.RGO < 1e7) {
        left.solutionGasRatio = state.celula[i - 1].flui.RS(state.celula[i - 1].pres, state.celula[i - 1].temp);
        left.oilVolumeFactor = state.celula[i - 1].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp, left.solutionGasRatio);
        left.waterVolumeFactor = state.celula[i - 1].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        left.solutionGasRatio = left.solutionGasRatio * 6.29 / 35.31467;
    } else {
        left.oilVolumeFactor = 1;
        left.solutionGasRatio = 0;
        left.waterVolumeFactor = 0.;
    }
    // in-situ BSW of the previous cell (in the march, cell i)
    state.celula[i - 1].FW = state.celula[i - 1].flui.BSW * left.waterVolumeFactor / (left.oilVolumeFactor + left.waterVolumeFactor * state.celula[i - 1].flui.BSW - state.celula[i - 1].flui.BSW * left.oilVolumeFactor);
    state.celula[i - 1].FWini = state.celula[i - 1].FW;
    // temperature at the boundary between cells i-1 and i: from the second iteration on, one could
    // use the temperature of cell i, already computed, but this can complicate
    // convergence; it is safer to keep the criterion in every iteration, so the temperature at the
    // boundary is taken equal to the temperature of cell i-1
    if (state.iterperm != 0 && state.arq.AceleraConvergPerm == 0)
        left.tmed = (state.celula[i].dx * state.celula[i].temp + state.celula[i].dxL * state.celula[i].tempL) / (state.celula[i].dx + state.celula[i].dxL);
    else
        left.tmed = state.celula[i - 1].temp;
    // first test: no sources in cell i-1:
    if (state.celula[i - 1].acsr.tipo != kAccessoryGasInjection && state.celula[i - 1].acsr.tipo != kAccessoryLiquidInjection && state.celula[i - 1].acsr.tipo != kAccessoryInflowPerformance && state.celula[i - 1].acsr.tipo != kAccessoryMultipleSource && (state.celula[i - 1].acsr.tipo != kAccessoryLeak || (state.celula[i - 1].acsr.tipo == kAccessoryLeak && state.celula[i - 1].acsr.fontechk.abertura <= 1e-6)) &&
        state.celula[i - 1].acsr.tipo != kAccessoryRadialPorous && state.celula[i - 1].acsr.tipo != kAccessoryPorous2D) {
        carryUpstreamCompositionIntoCell(state, left, i);
    } else {
        mixUpstreamSourceIntoCell(state, left, source, i, tH, tL, fluF);
    }
    // mixture mass flow rate update:
    state.celula[i].MC = state.celula[i - 1].MC + state.celula[i - 1].fontemassCR + state.celula[i - 1].fontemassLR + state.celula[i - 1].fontemassGR;
    state.celula[i - 1].MR = state.celula[i].MC;
    if (i < state.ncel)
        state.celula[i + 1].ML = state.celula[i].MC;
    state.celula[i - 1].MRini = state.celula[i - 1].MR;

    double pmed = state.celula[i].presaux + state.celula[i - 1].acsr.dpB / units::kPascalPerKgfPerCm2;
    double rhog;
    double rhol;
    // liquid mass flow rate and volumetric flow rates:

    refreshCompositionalFlashFromNeighbour(state, i, pmed, left.tmed);
    double titulo = state.celula[i].flui.dVaporMassFraction;

    ProFlu fluI;
    if (state.celula[i].MC >= 0 && i > 0) {
        fluI = state.celula[i - 1].flui;
    } else {
        fluI = state.celula[i].flui;
    }
    if (state.arq.tipoFluido == 0) {
        left.solutionGasRatio = state.celula[i].flui.RS(pmed, left.tmed);
        left.oilVolumeFactor = state.celula[i].flui.BOFunc(pmed, left.tmed, left.solutionGasRatio);
        left.solutionGasRatio = left.solutionGasRatio * 6.29 / 35.31467;
        left.waterVolumeFactor = state.celula[i].flui.BAFunc(pmed, left.tmed);

        if (titulo < 1. - 1e-15)
            state.celula[i].FW = state.celula[i].flui.BSW * left.waterVolumeFactor / (left.oilVolumeFactor + left.waterVolumeFactor * state.celula[i].flui.BSW - state.celula[i].flui.BSW * left.oilVolumeFactor);
        else
            state.celula[i].FW = 1.;
        double ro = state.celula[i].flui.MasEspoleo(pmed, left.tmed);
        double ra = state.celula[i].flui.MasEspAgua(pmed, left.tmed);
        double rc = state.celula[i].fluicol.MasEspFlu(pmed, left.tmed);
        double denom = rc * state.celula[i].bet + (1 - state.celula[i].bet) * state.celula[i].FW * ra;
        if (titulo < 1. - 1e-15) {
            denom += (1 - state.celula[i].bet) * (1. - state.celula[i].FW) * ro / (1. - titulo);
            state.celula[i].QL = state.celula[i].MC / denom;

            state.celula[i].Mliqini = state.celula[i].QL * (state.celula[i].bet * rc + (1 - state.celula[i].bet) * (state.celula[i].FW * ra +
                                                                                            (1. - state.celula[i].FW) * ro));
        } else if (state.celula[i].flui.BSW > 1.e-15 || state.celula[i - 1].betI > 1.e-15) {
            state.celula[i].Mliqini = state.celula[i - 1].QL * state.celula[i - 1].rpCi * (1. - state.celula[i - 1].betI) * (1. - left.titV) +
                                state.celula[i - 1].fontemassLR * (1. - source.tit) +
                                state.celula[i - 1].QL * state.celula[i - 1].betI * state.celula[i - 1].rcCi + state.celula[i - 1].fontemassCR;
            state.celula[i].QL = state.celula[i].Mliqini / denom;
        } else {
            state.celula[i].Mliqini = 0.;
            state.celula[i].QL = 0.;
        }
    } else {
        double ro = state.celula[i].flui.MasEspoleo(pmed, left.tmed);
        double rc = state.celula[i].fluicol.MasEspFlu(pmed, left.tmed);
        double qo = left.mHidro * (1. - titulo) / ro;
        double qc = left.mComp / rc;
        if (fabs(qo + qc) > 1e-15)
            state.celula[i].bet = qc / (qo + qc);
        else
            state.celula[i].bet = state.celula[i - 1].bet;
        double bet = state.celula[i].bet;
        double denom;
        if (titulo < 1. - 1e-15) {
            denom = rc * bet + (1. - bet) * ro;
            state.celula[i].QL = (left.mHidro * (1. - titulo) + left.mComp) / denom;
            state.celula[i].Mliqini = state.celula[i].QL * (state.celula[i].bet * rc + (1 - state.celula[i].bet) * ro);
        } else if (bet > (1 - 1e-15)) {
            state.celula[i].Mliqini = state.celula[i - 1].QL * state.celula[i - 1].betI * state.celula[i - 1].rcCi + state.celula[i - 1].fontemassCR;
            state.celula[i].QL = state.celula[i].Mliqini / (rc * bet + (1. - bet) * ro);
        } else {
            state.celula[i].Mliqini = 0.;
            state.celula[i].QL = 0.;
        }
    }

    state.celula[i - 1].MliqiniR = state.celula[i].Mliqini;
    if (i < state.ncel)
        state.celula[i + 1].MliqiniL = state.celula[i].Mliqini;
    rhog = state.celula[i].rgCi = state.celula[i].flui.MasEspGas(pmed, left.tmed);

    // densities at the cell's left interface
    state.celula[i].rpCi = state.celula[i].flui.MasEspLiq(pmed, left.tmed);
    state.celula[i].rcCi = state.celula[i].fluicol.MasEspFlu(pmed, left.tmed);
    rhol = (1 - state.celula[i].bet) * state.celula[i].rpCi + state.celula[i].bet * state.celula[i].rcCi;
    // volumetric flow rates:
    if (i < state.ncel)
        state.celula[i + 1].QLL = state.celula[i].QL;
    state.celula[i - 1].QLR = state.celula[i].QL;
    state.celula[i].QG = (state.celula[i].MC - state.celula[i].Mliqini) / rhog;
    // Volume fractions:
    applyCompositionalPhaseRegime(state, dependencies, i, rhol, rhog);
    if (fabs(state.celula[i].QL) > 1e-15 && fabs(state.celula[i].MComp) > 1e-15) {
        double hol0 = 1. - state.celula[i - 1].alf;
        double hol1 = 1. - state.celula[i].alf;
        state.celula[i].fluicol.TR = (state.celula[i - 1].fluicol.TR * state.celula[i - 1].MComp + state.celula[i - 1].fontemassCR * source.residenceTime) / state.celula[i].MComp;
        state.celula[i].fluicol.TR = state.celula[i].fluicol.TR + (0.5 * state.celula[i - 1].duto.area * state.celula[i - 1].dx * hol0 +
                                                       0.5 * state.celula[i].duto.area * state.celula[i].dx * hol1) /
                                                          state.celula[i].QL;
    } else
        state.celula[i].fluicol.TR = state.celula[i - 1].fluicol.TR;
}

void advanceSteadyMass(const SteadyStateState &state, const SteadyDependencies &dependencies, int i) {

    if (state.celula[i - 1].acsr.tipo == kAccessoryGasInjection && state.celula[i - 1].acsr.injg.QGas < 0) {
        state.celula[i - 1].acsr.injg.FluidoPro = state.celula[i - 1].flui;
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryLiquidInjection && state.celula[i - 1].acsr.injl.QLiq < 0) {
        state.celula[i - 1].acsr.injl.FluidoPro = state.celula[i - 1].flui;
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryMultipleSource && state.celula[i - 1].acsr.injm.MassC + state.celula[i - 1].acsr.injm.MassG + state.celula[i - 1].acsr.injm.MassP < 0) {
        state.celula[i - 1].acsr.injm.FluidoPro = state.celula[i - 1].flui;
    }

    sources::renewSourceTerms(dependencies.sources, i - 1); // checks whether the cell has a source and computes the
    // mass flow rates of produced liquid (oil+water), gas and complementary liquid
    // relation between the source at the left and at the right of a cell:
    state.celula[i].fontemassLL = state.celula[i - 1].fontemassLR;
    state.celula[i].fontemassCL = state.celula[i - 1].fontemassCR;
    state.celula[i].fontemassGL = state.celula[i - 1].fontemassGR;
    state.celula[i].MComp = state.celula[i - 1].MComp + state.celula[i - 1].fontemassCR;

    double trF = 0.;
    double sinalQ = 1.;
    if (i > 1) {
        if (fabs(state.celula[i - 1].QL + state.celula[i - 1].QG) > 1e-15)
            sinalQ = (state.celula[i - 1].QL + state.celula[i - 1].QG) / fabs(state.celula[i - 1].QL + state.celula[i - 1].QG);
    } else {
        if (fabs(state.celula[i - 1].fontemassLR + state.celula[i - 1].fontemassCR + state.celula[i - 1].fontemassGR) > 1e-15)
            sinalQ = (state.celula[i - 1].fontemassLR + state.celula[i - 1].fontemassCR + state.celula[i - 1].fontemassGR) /
                     fabs(state.celula[i - 1].fontemassLR + state.celula[i - 1].fontemassCR + state.celula[i - 1].fontemassGR);
    }
    double oilVolumeFactorInSitu;
    double waterVolumeFactorInSitu;
    double fwI = 0;
    // maximum and minimum temperatures for a possible re-evaluation of the
    // ASTM method when fluids mix and the dead-oil viscosity model, if it is
    // the ASTM one working with a pair of temperatures, is to be updated
    double tL;
    if (state.arq.flashCompleto == 1 && (state.arq.tabent.tmin - 0) > (*state.vg1dSP).localtiny)
        tL = state.arq.tabent.tmin + 0.1;
    else
        tL = 0.;
    double tH;
    if (state.arq.flashCompleto == 1 && (70 - state.arq.tabent.tmax) < (*state.vg1dSP).localtiny)
        tH = state.arq.tabent.tmax - 0.1;
    else
        tH = 70.;
    double bo;
    double ba;
    double solutionGasRatio;
    // computes RS, Bo and Ba in the cell before cell i
    if (state.celula[i - 1].flui.RGO < 1e7) {
        solutionGasRatio = state.celula[i - 1].flui.RS(state.celula[i - 1].pres, state.celula[i - 1].temp);
        bo = state.celula[i - 1].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp, solutionGasRatio);
        ba = state.celula[i - 1].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        solutionGasRatio = solutionGasRatio * 6.29 / 35.31467;
    } else {
        bo = 1;
        solutionGasRatio = 0;
        ba = 0.;
    }
    // in-situ BSW of the previous cell (in the march, cell i)
    state.celula[i - 1].FW = state.celula[i - 1].flui.BSW * ba / (bo + ba * state.celula[i - 1].flui.BSW - state.celula[i - 1].flui.BSW * bo);
    state.celula[i - 1].FWini = state.celula[i - 1].FW;
    double tmed;
    // temperature at the boundary between cells i-1 and i: from the second iteration on, one could
    // use the temperature of cell i, already computed, but this can complicate
    // convergence; it is safer to keep the criterion in every iteration, so the temperature at the
    // boundary is taken equal to the temperature of cell i-1
    if (state.iterperm != 0 && state.arq.AceleraConvergPerm == 0)
        tmed = (state.celula[i].dx * state.celula[i].temp + state.celula[i].dxL * state.celula[i].tempL) / (state.celula[i].dx + state.celula[i].dxL);
    else
        tmed = state.celula[i - 1].temp;
    // first test: no sources in cell i-1:
    if (state.celula[i - 1].acsr.tipo != kAccessoryGasInjection && state.celula[i - 1].acsr.tipo != kAccessoryLiquidInjection && state.celula[i - 1].acsr.tipo != kAccessoryInflowPerformance && state.celula[i - 1].acsr.tipo != kAccessoryMultipleSource && (state.celula[i - 1].acsr.tipo != kAccessoryLeak || (state.celula[i - 1].acsr.tipo == kAccessoryLeak && state.celula[i - 1].acsr.fontechk.abertura <= 1e-6)) && state.celula[i - 1].acsr.tipo != kAccessoryRadialPorous && state.celula[i - 1].acsr.tipo != kAccessoryPorous2D) {
        applySteadyMassWithoutSource(state, i, bo, solutionGasRatio, tmed, oilVolumeFactorInSitu, waterVolumeFactorInSitu, fwI);
    }
    // a gas source in cell i-1, which changes the GOR and the gas density in i
    else if (state.celula[i - 1].acsr.tipo == kAccessoryGasInjection && state.celula[i - 1].acsr.injg.seco == 1) {
        applySteadyMassDryGasInjection(state, i, bo, solutionGasRatio, tmed, oilVolumeFactorInSitu, waterVolumeFactorInSitu, fwI);
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryGasInjection && state.celula[i - 1].acsr.injg.seco == 0) {
        applySteadyMassWetGasInjection(state, i, tL, tH, bo, ba, solutionGasRatio, tmed, trF, oilVolumeFactorInSitu, waterVolumeFactorInSitu, fwI);
    }
    // a liquid source in cell i-1:
    else if (state.celula[i - 1].acsr.tipo == kAccessoryLiquidInjection) {
        applySteadyMassLiquidInjection(state, i, tL, tH, bo, ba, solutionGasRatio, tmed, trF, oilVolumeFactorInSitu, waterVolumeFactorInSitu, fwI);
    }
    // an IPR in cell i-1:
    else if (state.celula[i - 1].acsr.tipo == kAccessoryInflowPerformance) {
        applySteadyMassInflowPerformance(state, i, tL, tH, bo, ba, solutionGasRatio, tmed, trF, oilVolumeFactorInSitu, waterVolumeFactorInSitu, fwI);
    }
    // a mass source in cell i-1:
    else if (state.celula[i - 1].acsr.tipo == kAccessoryMultipleSource) {
        applySteadyMassMultipleSource(state, i, tL, tH, bo, ba, solutionGasRatio, tmed, trF, oilVolumeFactorInSitu, waterVolumeFactorInSitu, fwI);
    }
    // special case, a leak:
    else if (state.celula[i - 1].acsr.tipo == kAccessoryLeak && state.celula[i - 1].acsr.fontechk.abertura > 1e-6) {
        applySteadyMassLeakSource(state, i, tL, tH, bo, solutionGasRatio, tmed, oilVolumeFactorInSitu, waterVolumeFactorInSitu, fwI);
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryRadialPorous) {
        applySteadyMassRadialPorous(state, i, tL, tH, bo, ba, solutionGasRatio, tmed, trF, oilVolumeFactorInSitu, waterVolumeFactorInSitu, fwI);
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryPorous2D) {
        applySteadyMassPorous2D(state, i, tL, tH, bo, ba, solutionGasRatio, tmed, trF, oilVolumeFactorInSitu, waterVolumeFactorInSitu, fwI);
    }

    // mixture mass flow rate update:
    state.celula[i].MC = state.celula[i - 1].MC + state.celula[i - 1].fontemassCR + state.celula[i - 1].fontemassLR + state.celula[i - 1].fontemassGR;
    state.celula[i - 1].MR = state.celula[i].MC;
    if (i < state.ncel)
        state.celula[i + 1].ML = state.celula[i].MC;
    state.celula[i - 1].MRini = state.celula[i - 1].MR;
    double pmed = state.celula[i].presaux;
    double rhog;
    double rhol = 1000.;
    // liquid mass flow rate and volumetric flow rates:
    if (state.celula[i].flui.RGO < 1e7) { // With liquid
        finalizeSteadyMassWithLiquid(state, i, fwI, tmed, pmed, rhog, rhol);
    } else {
        state.celula[i].Mliqini = 0.;
        state.celula[i - 1].MliqiniR = state.celula[i].Mliqini;
        if (i < state.ncel)
            state.celula[i + 1].MliqiniL = state.celula[i].Mliqini;
        state.celula[i].QL = 0.;
        if (i < state.ncel)
            state.celula[i + 1].QLL = state.celula[i].QL;
        state.celula[i - 1].QLR = state.celula[i].QL;
        pmed = state.celula[i].presaux + state.celula[i - 1].acsr.dpB / units::kPascalPerKgfPerCm2;
        state.celula[i].rpCi = state.celula[i].flui.MasEspLiq(pmed, tmed);
        state.celula[i].rcCi = state.celula[i].fluicol.MasEspFlu(pmed, tmed);
        rhog = state.celula[i].rgCi = state.celula[i].flui.MasEspGas(pmed, tmed);
        state.celula[i].QG = (state.celula[i].MC) / rhog;
    }
    // Volume fractions:
    if (fabs(state.celula[i].QG + state.celula[i].QL) < (*state.vg1dSP).localtiny) {
        finalizeSteadyMassNoFlow(state, i);
    } else if (fabs(state.celula[i].QG) < (*state.vg1dSP).localtiny) { // liquid only:
        finalizeSteadyMassLiquidOnly(state, i);
    } else if (fabs(state.celula[i].QL) < (*state.vg1dSP).localtiny * 1e-6) { // gas only:
        finalizeSteadyMassGasOnly(state, i);
    } else { // two-phase
        finalizeSteadyMassTwoPhase(state, dependencies, i, rhog, rhol);
    }

    if (fabs(state.celula[i].QL) > 1e-15 && fabs(state.celula[i].MComp) > 1e-15) {
        double hol0 = 1. - state.celula[i - 1].alf;
        double hol1 = 1. - state.celula[i].alf;
        state.celula[i].fluicol.TR = (state.celula[i - 1].fluicol.TR * state.celula[i - 1].MComp + state.celula[i - 1].fontemassCR * trF) / state.celula[i].MComp;
        state.celula[i].fluicol.TR = state.celula[i].fluicol.TR + (0.5 * state.celula[i - 1].duto.area * state.celula[i - 1].dx * hol0 +
                                                       0.5 * state.celula[i].duto.area * state.celula[i].dx * hol1) /
                                                          state.celula[i].QL;
    } else
        state.celula[i].fluicol.TR = state.celula[i - 1].fluicol.TR;
}

double areaChangePressureDrop(const SteadyStateState &state, int i, double rhomix, double rey, double jmix) {
    double dpArea = 0.;
    if ((state.celula[i].duto.area != state.celula[i].dutoR.area && rey > 2400) && (state.celula[i].mudaArea == 1 && (fabs(jmix) >= 0.1))) {
        double areaMenor;
        double areaMaior;
        double bernou;
        double perdLoc;
        bernou = 0.5 * (state.celula[i].MR * state.celula[i].MR / (state.celula[i].duto.area * state.celula[i].duto.area * rhomix)) *
                 (1. - pow(state.celula[i].duto.area / state.celula[i].dutoR.area, 2.));
        if (state.celula[i].duto.area > state.celula[i].dutoR.area) {
            areaMenor = state.celula[i].dutoR.area;
            areaMaior = state.celula[i].duto.area;
            if (state.celula[i].MR > 0.) {
                perdLoc = 0.42 * 0.5 * (state.celula[i].MR * state.celula[i].MR / (state.celula[i].duto.area * state.celula[i].duto.area * rhomix)) *
                          (1. - pow(state.celula[i].duto.area / state.celula[i].dutoR.area, 2.));
            } else {
                double expanse = (1. - pow(areaMenor / areaMaior, 2.));
                perdLoc = 0.5 * (state.celula[i].MR * state.celula[i].MR / (areaMenor * areaMenor * rhomix)) * expanse * expanse;
            }
        } else {
            areaMenor = state.celula[i].duto.area;
            areaMaior = state.celula[i].dutoR.area;
            if (state.celula[i].MR < 0.) {
                perdLoc = 0.42 * 0.5 * (state.celula[i].MR * state.celula[i].MR / (state.celula[i].duto.area * state.celula[i].duto.area * rhomix)) *
                          (1. - pow(state.celula[i].duto.area / state.celula[i].dutoR.area, 2.));
            } else {
                double expanse = (1. - pow(areaMenor / areaMaior, 2.));
                perdLoc = -0.5 * (state.celula[i].MR * state.celula[i].MR / (areaMenor * areaMenor * rhomix)) * expanse * expanse;
            }
        }
        dpArea = bernou + perdLoc;
    }
    return dpArea / units::kPascalPerKgfPerCm2;
}

double steadyPressureAtLastCell(const SteadyStateState &state) {

    double dx = 0.5 * state.celula[state.ncel].dx;
    double dia = state.celula[state.ncel].duto.a;
    double area = 0.25 * std::numbers::pi * dia * dia;
    double si = state.celula[state.ncel].duto.peri;
    double alfmed = state.celula[state.ncel].alf;
    double betmed = state.celula[state.ncel].bet;
    double rhog = state.celula[state.ncel].flui.MasEspGas(state.celula[state.ncel].pres, state.celula[state.ncel].temp);
    double rhol = (1. - betmed) * state.celula[state.ncel].flui.MasEspLiq(state.celula[state.ncel].pres, state.celula[state.ncel].temp) + betmed * state.celula[state.ncel].fluicol.MasEspFlu(state.celula[state.ncel].pres, state.celula[state.ncel].temp);
    double ugsmed = (state.celula[state.ncel].MC - state.celula[state.ncel].Mliqini) / (area * rhog);
    double ulsmed = state.celula[state.ncel].Mliqini / (area * rhol);

    double j = ugsmed + ulsmed;
    double sinalJ = 1.;
    if (fabs(j) > 1e-15)
        sinalJ = j / fabs(j);

    double rhomix = alfmed * rhog + (1 - alfmed) * rhol;
    double viscmix = alfmed * state.celula[state.ncel].flui.ViscGas(state.celula[state.ncel].pres, state.celula[state.ncel].temp) + (1 - alfmed) * ((1. - betmed) * state.celula[state.ncel].flui.ViscOleo(state.celula[state.ncel].pres, state.celula[state.ncel].temp) + betmed * state.celula[state.ncel].fluicol.VisFlu(state.celula[state.ncel].pres, state.celula[state.ncel].temp));

    double re1;
    if (state.celula[state.ncel].duto.revest == 0)
        re1 = state.celula[state.ncel].Rey(state.celula[state.ncel].duto.a, j, rhomix, viscmix);
    else {
        double dhid = 4 * area / si;
        re1 = state.celula[state.ncel].Rey(dhid, j, rhomix, viscmix);
    }
    double f1 = state.celula[state.ncel].fric(re1, state.celula[state.ncel].duto.rug / dia);
    double gradfric = state.celula[state.ncel].dPdLFric * (0.5 * f1 * rhomix * (fabs(j) * j) * si * dx / area);
    double gradhidro = state.celula[state.ncel].dPdLHidro * (kGravity * sin(state.celula[state.ncel].duto.teta) * rhomix * dx);
    return -(1. * gradfric + gradhidro) / units::kPascalPerKgfPerCm2;
}

void advanceUpstreamSteadyPressure(const SteadyStateState &state, int i, int RK) {

    if (state.arq.tipoModeloDrift == 1) {
        double dx = 0.5 * state.celula[i].dxL;
        double dia = state.celula[i].dutoL.a;
        double area = 0.25 * std::numbers::pi * dia * dia;
        double si = state.celula[i].dutoL.peri;
        if (RK == 0) {
            double alfmed = state.celula[i - 1].alf;
            double betmed = state.celula[i - 1].bet;
            double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i - 1].pres, state.celula[i - 1].temp);
            double rhol = (1. - betmed) * state.celula[i - 1].flui.MasEspLiq(state.celula[i - 1].pres, state.celula[i - 1].temp) + betmed * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i - 1].pres, state.celula[i - 1].temp);
            double ugsmed = (state.celula[i - 1].MC - state.celula[i - 1].Mliqini) / (area * rhog);
            double ulsmed = state.celula[i - 1].Mliqini / (area * rhol);
            double j = ugsmed + ulsmed;
            double sinalJ = 1.;
            if (fabs(j) > 1e-15)
                sinalJ = j / fabs(j);

            double rhomix = alfmed * rhog + (1 - alfmed) * rhol;
            double visl = ((1. - betmed) * state.celula[i - 1].flui.ViscOleo(state.celula[i - 1].pres, state.celula[i - 1].temp) + betmed * state.celula[i - 1].fluicol.VisFlu(state.celula[i - 1].pres, state.celula[i - 1].temp));
            double viscmix = alfmed * state.celula[i - 1].flui.ViscGas(state.celula[i - 1].pres, state.celula[i - 1].temp) + (1 - alfmed) * visl;

            double re1;
            if (state.celula[i].dutoL.revest == 0)
                re1 = state.celula[i - 1].Rey(state.celula[i].dutoL.a, j, rhomix, viscmix);
            else {
                double dhid = 4 * area / si;
                re1 = state.celula[i - 1].Rey(dhid, j, rhomix, viscmix);
            }
            double f1 = state.celula[i - 1].fric(re1, state.celula[i].dutoL.rug / dia);
            if (i > 1 && state.celula[i - 1].fluicol.tipoF == 2) {
                f1 *= (1 - state.celula[i - 1].dR);
            }
            double gradfric = state.celula[i - 1].dPdLFric * (0.5 * f1 * rhomix * (fabs(j) * j) * si * dx / area);
            double gradhidro = state.celula[i - 1].dPdLHidro * (kGravity * sin(state.celula[i].dutoL.teta) * rhomix * dx);
            state.celula[i].presaux = state.celula[i - 1].pres - (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;

            state.celula[i].termoHidro = sinalJ * gradhidro / dx;
            state.celula[i].termoFric = gradfric / dx;
        } else {
            double alfmed = state.celula[i].alf;
            double betmed = state.celula[i].bet;
            double razdx = state.celula[i].dx / (state.celula[i].dx + state.celula[i].dxL);
            double tmed = razdx * state.celula[i].temp + (1. - razdx) * state.celula[i - 1].temp;
            double pmed = state.celula[i].presaux;
            double rhog = state.celula[i - 1].flui.MasEspGas(pmed, tmed);
            double rhol = (1. - betmed) * state.celula[i - 1].flui.MasEspLiq(pmed, tmed) + betmed * state.celula[i - 1].fluicol.MasEspFlu(pmed, tmed);
            double ugsmed = (state.celula[i].QG) / (area);
            double ulsmed = state.celula[i].QL / (area);
            double j = ugsmed + ulsmed;
            double sinalJ = 1.;
            if (fabs(j) > 1e-15)
                sinalJ = j / fabs(j);

            double rhomix = alfmed * rhog + (1 - alfmed) * rhol;
            double viscmix = alfmed * state.celula[i - 1].flui.ViscGas(pmed, tmed) + (1 - alfmed) * ((1. - betmed) * state.celula[i - 1].flui.ViscOleo(pmed, tmed) + betmed * state.celula[i - 1].fluicol.VisFlu(pmed, tmed));

            double re1;
            if (state.celula[i].dutoL.revest == 0)
                re1 = state.celula[i - 1].Rey(state.celula[i].dutoL.a, j, rhomix, viscmix);
            else {
                double dhid = 4 * area / si;
                re1 = state.celula[i - 1].Rey(dhid, j, rhomix, viscmix);
            }
            double f1 = state.celula[i - 1].fric(re1, state.celula[i].dutoL.rug / dia);
            double gradfric = state.celula[i - 1].dPdLFric * (0.5 * f1 * rhomix * (fabs(j) * j) * si * dx / area);
            double gradhidro = state.celula[i - 1].dPdLHidro * (kGravity * sin(state.celula[i].dutoL.teta) * rhomix * dx);
            state.celula[i].presaux = state.celula[i - 1].pres - (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;

            state.celula[i].termoHidro = sinalJ * gradhidro / dx;
            state.celula[i].termoFric = gradfric / dx;
        }
    } else {
        double holdup;
        double frictionGrad;
        double gravityGrad;
        double totalGrad;
        double reynolds;
        unsigned char flowType;

        double dx = 0.5 * state.celula[i].dxL;
        executarCorrelacao(state.celula, i, 1, state.arq.AceleraConvergPerm,
                           state.celula[i - 1].correlacaoMR2,
                           holdup, frictionGrad, gravityGrad, totalGrad,
                           reynolds, flowType);

        double gradfric = state.celula[i - 1].dPdLFric * frictionGrad * 22620.6 * dx;
        double gradhidro = state.celula[i - 1].dPdLHidro * gravityGrad * 22620.6 * dx;
        state.celula[i].presaux = state.celula[i - 1].pres - (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;

        state.celula[i].termoHidro = gradhidro / dx;
        state.celula[i].termoFric = gradfric / dx;
    }
}

void advanceDownstreamSteadyPressure(const SteadyStateState &state, int i, int RK) {

    double dx;
    double dia;
    double area;
    double si;
    double alfmed;
    double betmed;
    double rhog;
    double rhol;
    double ugsmed;
    double ulsmed;
    double j;

    double rhomix;
    double viscmix;
    double re1;
    double f1;
    double gradfric;
    double gradhidro;

    double tmed;

    double dpArea = 0.;

    dx = 0.5 * state.celula[i].dx;
    dia = state.celula[i].duto.a;
    area = 0.25 * std::numbers::pi * dia * dia;
    si = state.celula[i].duto.peri;

    if (state.arq.tipoModeloDrift == 1) {
        if (RK == 0) {
            alfmed = state.celula[i].alf;
            betmed = state.celula[i].bet;
            double razdx = state.celula[i].dx / (state.celula[i].dx + state.celula[i].dxL);
            if (state.arq.AceleraConvergPerm == 0)
                tmed = razdx * state.celula[i].temp + (1. - razdx) * state.celula[i - 1].temp;
            else
                tmed = state.celula[i - 1].temp;
            double pmed = state.celula[i].presaux + state.celula[i - 1].acsr.dpB / units::kPascalPerKgfPerCm2;
            rhog = state.celula[i].rgCi;
            rhol = (1. - betmed) * state.celula[i].rpCi + betmed * state.celula[i].rcCi;
            ugsmed = (state.celula[i].QG) / (area);
            ulsmed = state.celula[i].QL / (area);
            j = ugsmed + ulsmed;
            double sinalJ = 1.;
            if (fabs(j) > 1e-15)
                sinalJ = j / fabs(j);

            rhomix = alfmed * rhog + (1 - alfmed) * rhol;
            double visl = ((1. - betmed) * state.celula[i].flui.ViscOleo(pmed, tmed) + betmed * state.celula[i].fluicol.VisFlu(pmed, tmed));
            viscmix = alfmed * state.celula[i].flui.ViscGas(pmed, tmed) + (1 - alfmed) * visl;

            if (state.celula[i].duto.revest == 0)
                re1 = state.celula[i].Rey(state.celula[i].duto.a, j, rhomix, viscmix);
            else {
                double dhid = 4 * area / si;
                re1 = state.celula[i].Rey(dhid, j, rhomix, viscmix);
            }
            f1 = state.celula[i].fric(re1, state.celula[i].duto.rug / dia);
            if (state.celula[i].fluicol.tipoF == 2) {
                double reL;
                if (fabs(state.celula[i].MComp) > 1e-15) {
                    double ulmed;
                    if (alfmed < 1 - 1e-15)
                        ulmed = ulsmed / (1 - alfmed);
                    else
                        ulmed = 0.;
                    if (state.celula[i].duto.revest == 0)
                        reL = state.celula[i].Rey(state.celula[i].duto.a, ulmed, rhol, visl);
                    else {
                        double dhid = 4 * area / si;
                        reL = state.celula[i].Rey(dhid, ulmed, rhol, visl);
                    }
                    state.celula[i].dR = state.celula[i].fluicol.calcDR(reL);
                } else
                    state.celula[i].dR = 0.;
                f1 *= (1 - state.celula[i].dR);
            }
            gradfric = state.celula[i].dPdLFric * (0.5 * f1 * rhomix * (fabs(j) * j) * si * dx / area);
            gradhidro = state.celula[i].dPdLHidro * (kGravity * sin(state.celula[i].duto.teta) * rhomix * dx);
            if (state.celula[i].mudaArea == 1)
                dpArea = areaChangePressureDrop(state, i - 1, rhomix, re1, fabs(j));

            state.celula[i].pres = pmed - (gradfric + gradhidro) / units::kPascalPerKgfPerCm2 + dpArea;
        } else {
            alfmed = state.celula[i].alf;
            betmed = state.celula[i].bet;
            tmed = state.celula[i].temp;
            double pmed = state.celula[i].pres;
            rhog = state.celula[i].flui.MasEspGas(pmed, tmed);
            rhol = (1. - betmed) * state.celula[i].flui.MasEspLiq(pmed, tmed) + betmed * state.celula[i].fluicol.MasEspFlu(pmed, tmed);
            ugsmed = (state.celula[i].MC - state.celula[i].Mliqini) / (area * rhog);
            ulsmed = state.celula[i].Mliqini / (area * rhol);
            j = ugsmed + ulsmed;
            double sinalJ = 1.;
            if (fabs(j) > 1e-15)
                sinalJ = j / fabs(j);

            rhomix = alfmed * rhog + (1 - alfmed) * rhol;
            viscmix = alfmed * state.celula[i].flui.ViscGas(pmed, tmed) + (1 - alfmed) * ((1. - betmed) * state.celula[i].flui.ViscOleo(pmed, tmed) + betmed * state.celula[i].fluicol.VisFlu(pmed, tmed));

            if (state.celula[i].duto.revest == 0)
                re1 = state.celula[i].Rey(state.celula[i].duto.a, j, rhomix, viscmix);
            else {
                double dhid = 4 * area / si;
                re1 = state.celula[i].Rey(dhid, j, rhomix, viscmix);
            }
            f1 = state.celula[i].fric(re1, state.celula[i].duto.rug / dia);
            gradfric = state.celula[i].dPdLFric * (0.5 * f1 * rhomix * (fabs(j) * j) * si * dx / area);
            gradhidro = state.celula[i].dPdLHidro * (kGravity * sin(state.celula[i].duto.teta) * rhomix * dx);
            if (state.celula[i].mudaArea == 1)
                dpArea = areaChangePressureDrop(state, i - 1, rhomix, re1, fabs(j));

            state.celula[i].pres = state.celula[i].presaux + state.celula[i - 1].acsr.dpB / units::kPascalPerKgfPerCm2 - (gradfric + gradhidro) / units::kPascalPerKgfPerCm2 + dpArea;
        }
    } else {
        double holdup;
        double frictionGrad;
        double gravityGrad;
        double totalGrad;
        double reynolds;
        unsigned char flowType;
        executarCorrelacao(state.celula, i, 2, state.arq.AceleraConvergPerm,
                           state.celula[i - 1].correlacaoMR2,
                           holdup, frictionGrad, gravityGrad, totalGrad,
                           reynolds, flowType);

        double gradfric = state.celula[i - 1].dPdLFric * frictionGrad * 22620.6 * dx;
        double gradhidro = state.celula[i - 1].dPdLHidro * gravityGrad * 22620.6 * dx;
        state.celula[i].pres = state.celula[i].presaux + state.celula[i - 1].acsr.dpB / units::kPascalPerKgfPerCm2 - (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;

        state.celula[i].termoHidro = gradhidro / dx;
        state.celula[i].termoFric = gradfric / dx;
    }
}

void advanceSteadyMassTransfer(const SteadyStateState &state, int i) {

    double fwd;
    double fwe;

    double razdx = state.celula[i].dxR / (state.celula[i].dx + state.celula[i].dxR);
    double razdxL = state.celula[i].dx / (state.celula[i].dx + state.celula[i].dxL);
    double tmed;
    tmed = razdx * state.celula[i + 1].temp + (1 - razdx) * state.celula[i].temp;
    double tmed0;
    if (i > 1) {
        tmed0 = razdxL * state.celula[i].temp + (1 - razdxL) * state.celula[i - 1].temp;
    } else
        tmed0 = state.celula[i].temp;

    double bo1 = state.celula[i].flui.BOFunc(state.celula[i].pres, state.celula[i].temp);
    double ba1 = state.celula[i].flui.BAFunc(state.celula[i].pres, state.celula[i].temp);
    fwd = state.celula[i].flui.BSW * ba1 / (bo1 + ba1 * state.celula[i].flui.BSW - state.celula[i].flui.BSW * bo1);
    double rsR = state.celula[i].flui.RS(state.celula[i + 1].presaux, tmed);
    double boR = state.celula[i].flui.BOFunc(state.celula[i + 1].presaux, tmed);
    double bo0;
    double ba0;
    double rsL;
    double boL;
    double dengD = state.celula[i].flui.Deng;
    double dengE;
    double rD = state.celula[i].flui.rDgD;
    double rE;
    if (i > 0) {
        bo0 = state.celula[i - 1].flui.BOFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        ba0 = state.celula[i - 1].flui.BAFunc(state.celula[i - 1].pres, state.celula[i - 1].temp);
        fwe = state.celula[i - 1].flui.BSW * ba0 / (bo0 + ba0 * state.celula[i - 1].flui.BSW - state.celula[i - 1].flui.BSW * bo0);
        rsL = state.celula[i - 1].flui.RS(state.celula[i].presaux, tmed0);
        boL = state.celula[i - 1].flui.BOFunc(state.celula[i].presaux, tmed0);
        state.celula[i - 1].flui.BAFunc(state.celula[i].presaux, tmed0);
        dengE = state.celula[i - 1].flui.Deng;
        rE = state.celula[i - 1].flui.rDgD;
    } else {
        bo0 = state.celula[i].flui.BOFunc(state.celula[i].pres, state.celula[i].temp);
        ba0 = state.celula[i].flui.BAFunc(state.celula[i].pres, state.celula[i].temp);

        fwe = state.celula[i].flui.BSW * ba0 / (bo0 + ba0 * state.celula[i].flui.BSW - state.celula[i].flui.BSW * bo0);
        rsL = state.celula[i].flui.RS(state.celula[i].presaux, tmed0);
        boL = state.celula[i].flui.BOFunc(state.celula[i].presaux, tmed0);
        state.celula[i].flui.BAFunc(state.celula[i].presaux, tmed0);
        dengE = state.celula[i].flui.Deng;
        rE = state.celula[i].flui.rDgD;
    }
    double betI;
    double betL;
    if (i < state.ncel) {
        betI = state.celula[i].betPigD;
        if (state.celula[i + 1].Mliqini < 0)
            betI = state.celula[i + 1].betPigE;
    } else
        betI = state.celula[i].betPigD;
    if (i > 0) {
        betL = state.celula[i - 1].betPigD;
        if (state.celula[i].Mliqini < 0)
            betL = state.celula[i].betPigE;
    } else
        betL = state.celula[i].betPigE;

    if (state.celula[i].acsr.tipo == kAccessoryNone)
        state.celula[i].transmassR = (-(state.celula[i + 1].QL * (1. - betI) * rD * dengD * kAirDensityAtStandardConditions * (1. - fwd) * rsR * (6.29 / 35.31467) / boR) + (state.celula[i].QL * (1. - betL) * rE * dengE * kAirDensityAtStandardConditions * (1. - fwe) * rsL * (6.29 / 35.31467) / boL));
    else
        state.celula[i].transmassR = 0.;

    state.celula[i].transmassR /= state.celula[i].dx;
    state.celula[i + 1].transmassL = state.celula[i].transmassR;
    state.celula[i].FonteMudaFase = state.celula[i].transmassR;
    if (i == state.ncel - 1) {
        state.celula[i + 1].transmassR = state.celula[i].transmassR;
        state.celula[i + 1].FonteMudaFase = state.celula[i].transmassR;
    }
}

void advanceSteadyGasMassTransfer(const SteadyStateState &state, int i) {

    if (state.celula[i].acsr.tipo == kAccessoryNone && fabs(state.celula[i + 1].flui.dVaporMassFraction - state.celula[i].flui.dVaporMassFraction) < 0.2) {
        state.celula[i].transmassR = ((state.celula[i + 1].MC - state.celula[i + 1].Mliqini) -
                                (state.celula[i].MC - state.celula[i].Mliqini));
    } else
        state.celula[i].transmassR = 0.;

    state.celula[i].transmassR /= state.celula[i].dx;
    state.celula[i + 1].transmassL = state.celula[i].transmassR;
    state.celula[i].FonteMudaFase = state.celula[i].transmassR;
    if (i == state.ncel - 1) {
        state.celula[i + 1].transmassR = state.celula[i].transmassR;
        state.celula[i + 1].FonteMudaFase = state.celula[i].transmassR;
    }
}

void refreshProperties(const SteadyStateState &state) {
    for (int i = 0; i <= state.ncel; i++) {
        state.celula[i].rpC = state.celula[i].rpCi =
            state.celula[i].flui.MasEspLiq(state.celula[i].pres, state.celula[i].temp);
        state.celula[i].rgC = state.celula[i].rgCi =
            state.celula[i].flui.MasEspGas(state.celula[i].pres, state.celula[i].temp);
        state.celula[i].rcC = state.celula[i].rcCi =
            state.celula[i].fluicol.MasEspFlu(state.celula[i].pres, state.celula[i].temp);
        state.celula[i].rpL = state.celula[i].rpLi =
            state.celula[i].flui.MasEspLiq(state.celula[i].presL, state.celula[i].tempL);
        state.celula[i].rgL = state.celula[i].rgLi =
            state.celula[i].flui.MasEspGas(state.celula[i].presL, state.celula[i].tempL);
        state.celula[i].rcL = state.celula[i].rcLi =
            state.celula[i].fluicol.MasEspFlu(state.celula[i].presL, state.celula[i].tempL);

        state.celula[i].mipC = state.celula[i].flui.ViscOleo(state.celula[i].pres, state.celula[i].temp);
        state.celula[i].migC = state.celula[i].flui.ViscGas(state.celula[i].pres, state.celula[i].temp);
        state.celula[i].micC = state.celula[i].fluicol.VisFlu(state.celula[i].pres, state.celula[i].temp);

        if (i > 0) {
            state.celula[i - 1].rpR = state.celula[i - 1].rpRi = state.celula[i].rpC;
            state.celula[i - 1].rgR = state.celula[i - 1].rgRi = state.celula[i].rgC;
            state.celula[i - 1].rcR = state.celula[i - 1].rcRi = state.celula[i].rcC;

            state.celula[i - 1].mipR = state.celula[i].mipC;
            state.celula[i - 1].migR = state.celula[i].migC;
            state.celula[i - 1].micR = state.celula[i].micC;
        }
        if (i == state.ncel) {
            state.celula[i].rpR = state.celula[i].rpRi = state.celula[i].rpC;
            state.celula[i].rgR = state.celula[i].rgRi = state.celula[i].rgC;
            state.celula[i].rcR = state.celula[i].rcRi = state.celula[i].rcC;

            state.celula[i].mipR = state.celula[i].mipC;
            state.celula[i].migR = state.celula[i].migC;
            state.celula[i].micR = state.celula[i].micC;
        }
    }
}

void refreshSteadyThermalVelocities(const SteadyStateState &state) {
    for (int i = 0; i <= state.ncel; i++) {
        double dia = state.celula[i].duto.a;
        double area = 0.25 * std::numbers::pi * dia * dia;
        double alfmed = state.celula[i].alf;
        double betmed = state.celula[i].bet;
        double rhol = (1. - betmed) * state.celula[i].rpC + betmed * state.celula[i].rcC;
        double rhog = state.celula[i].rgC;
        double cpl = (1. - betmed) * state.celula[i].flui.CalorLiq(state.celula[i].presini, state.celula[i].temp) + betmed * state.celula[i].fluicol.CalorLiq(state.celula[i].presini, state.celula[i].temp);
        double cvl = cpl;
        double cpg = state.celula[i].flui.CalorGas(state.celula[i].presini, state.celula[i].temp);
        double cvg = state.celula[i].flui.CalorGasVolMod(state.celula[i].presini, state.celula[i].temp, state.celula[i].rgC);
        double coefTempo = (rhol * (1 - alfmed) * cvl + rhog * alfmed * cvg) * area;
        double ugsmed = state.celula[i].QG / area;
        double ulsmed = state.celula[i].QL / area;
        double coefdxT = (rhol * ulsmed * cpl + rhog * ugsmed * cpg) * area;
        state.celula[i].VTemper = coefdxT / coefTempo;
    }
}

void computePseudoTransientTimeStep(const SteadyStateState &state) {
    state.dt = 100.;
    for (int i = 0; i <= state.ncel; i++) {
        double jmix = 0.;
        double dtaux;
        if (fabs(state.celula[i].VTemper) > jmix)
            jmix = fabs(state.celula[i].VTemper);
        if (fabs(jmix) > 1e-5)
            dtaux = 1.0 * state.celula[i].dx / jmix;
        else
            dtaux = state.dt;
        if (dtaux < state.dt)
            state.dt = dtaux;
    }
    if (state.arq.lingas == 1) {
        for (int i = 0; i <= state.ncelGas; i++) {
            double dtaux;
            double jmix = fabs(state.celulaG[i].VGasR / state.celulaG[i].u1L);
            if (fabs(jmix) > 1e-5)
                dtaux = state.celulaG[i].dx0 / jmix;
            else
                dtaux = state.dt;
            if (dtaux < state.dt)
                state.dt = dtaux;
        }
    }
    state.dt = 0.8 * state.dt;
    for (int i = 0; i <= state.ncel; i++)
        state.celula[i].dt = state.dt;
    if (state.arq.lingas == 1) {
        for (int i = 0; i <= state.ncelGas; i++)
            state.celulaG[i].dt = state.dt;
    }
}

void refreshUpstreamProductionPeriphery(const SteadyStateState &state, int i) {
    if (state.celula[i].presaux < 0.5)
        state.celula[i].presaux = 0.5;
    state.celula[i - 1].presauxR = state.celula[i].presaux;
    if (i < state.ncel)
        state.celula[i + 1].presauxL = state.celula[i].presaux;

    state.celula[i - 1].acsr.dpB = 0.;
    state.celula[i - 1].acsr.potB = 0.;
    state.celula[i - 1].acsr.potBT = 0.;
    double tmed;
    if (state.iterperm != 0 && state.arq.AceleraConvergPerm == 0)
        tmed = (state.celula[i].dx * state.celula[i].temp + state.celula[i].dxL * state.celula[i].tempL) / (state.celula[i].dx + state.celula[i].dxL);
    else
        tmed = state.celula[i - 1].temp;
    double sinalQ = 1.;
    if (fabs(state.celula[i - 1].QL + state.celula[i - 1].QG) > 1e-15)
        sinalQ = fabs(state.celula[i - 1].QL + state.celula[i - 1].QG) / (state.celula[i - 1].QL + state.celula[i - 1].QG);
    if (state.celula[i - 1].acsr.tipo == kAccessoryPump && state.celula[i - 1].acsr.bcs.freqnova > 1.) {
        double vazmix = fabs(state.celula[i - 1].QL + state.celula[i - 1].QG);
        double alf0 = state.celula[i - 1].alf;
        double bet0 = state.celula[i - 1].bet;
        double rhomis = (alf0 * state.celula[i - 1].flui.MasEspGas(state.celula[i].presaux, tmed) + (1 - alf0) * ((1 - bet0) * state.celula[i - 1].flui.MasEspLiq(state.celula[i].presaux, tmed) + bet0 * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i].presaux, tmed)));
        double vismis = alf0 * state.celula[i - 1].flui.ViscGas(state.celula[i].presaux, tmed) + (1 - alf0) * ((1. - bet0) * state.celula[i - 1].flui.ViscOleo(state.celula[i].presaux, tmed) + bet0 * state.celula[i].fluicol.VisFlu(state.celula[i].presaux, tmed));
        vazmix *= (86400 / 0.1589876);
        state.celula[i - 1].acsr.bcs.NovaVis(vismis, rhomis, vazmix);
        state.celula[i - 1].acsr.dpB = sinalQ * 0.3048 * state.celula[i - 1].acsr.bcs.Hvis * rhomis * kGravity;
        state.celula[i - 1].acsr.potB = state.celula[i - 1].acsr.bcs.Pvis * 745.7;
        state.celula[i - 1].acsr.potTermo = (1. - state.celula[i - 1].acsr.bcs.Evis / 100.) * state.celula[i - 1].acsr.potB;
        if (state.celula[i - 1].acsr.bcs.eficM > 0.)
            state.celula[i - 1].acsr.potBT = (1. + 100. * (1. - state.celula[i - 1].acsr.bcs.eficM / 100.) / state.celula[i - 1].acsr.bcs.eficM) * state.celula[i - 1].acsr.potB;
        else
            state.celula[i - 1].acsr.potBT = 0.;
        state.celula[i - 1].acsr.potTermo += state.celula[i - 1].acsr.potBT * (1. - state.celula[i - 1].acsr.bcs.eficM / 100.) * state.celula[i - 1].acsr.bcs.fracTermMotorEfic;

    } else if (state.celula[i - 1].acsr.tipo == 7) {
        state.celula[i - 1].acsr.dpB = sinalQ * state.celula[i - 1].acsr.delp * units::kPascalPerKgfPerCm2;
        double bet0 = state.celula[i - 1].bet;
        double rhog = state.celula[i - 1].flui.MasEspGas(state.celula[i].presaux, tmed);
        double rhol = ((1 - bet0) * state.celula[i - 1].flui.MasEspLiq(state.celula[i].presaux, tmed) + bet0 * state.celula[i - 1].fluicol.MasEspFlu(state.celula[i].presaux, tmed));
        double qgMon = (state.celula[i - 1].MC - state.celula[i - 1].Mliqini) / rhog;
        double qlmon = state.celula[i - 1].Mliqini / rhol;
        double npoli = 1.;
        if (state.celula[i - 1].acsr.tipoCompGas == 0) {
            npoli = state.celula[i - 1].flui.ConstAdG(state.celula[i - 1].pres, state.celula[i - 1].temp);
            if ((npoli - 1.05) < 1e-2)
                npoli = 1.05;
        } else if (state.celula[i - 1].acsr.tipoCompGas == 1)
            npoli = state.celula[i - 1].acsr.fatPoli;
        double Wcomp;
        double Wbomb;
        Wbomb = (100. / state.celula[i - 1].acsr.eficLiq) * state.celula[i - 1].acsr.dpB * qlmon;
        double wcompiso = -state.celula[i].presaux * units::kPascalPerKgfPerCm2 * qgMon * log(state.celula[i].presaux / (state.celula[i].presaux + state.celula[i - 1].acsr.delp));
        if (state.celula[i - 1].acsr.tipoCompGas != 2)
            Wcomp = -(state.celula[i].presaux * units::kPascalPerKgfPerCm2 * qgMon / (1. - npoli)) *
                    (pow(1 + sinalQ * state.celula[i - 1].acsr.delp / state.celula[i].presaux, (npoli - 1.) / npoli) - 1.);
        else
            Wcomp = wcompiso;
        Wcomp *= (100. / state.celula[i - 1].acsr.eficGas);
        state.celula[i - 1].acsr.potB = sinalQ * (Wcomp + Wbomb);
        state.celula[i - 1].acsr.potTermo = sinalQ * ((1. - state.celula[i - 1].acsr.eficLiq / 100.) * Wbomb + (1. - state.celula[i - 1].acsr.eficGas / 100.) * Wcomp);
        state.celula[i - 1].acsr.potBT = state.celula[i - 1].acsr.potB;
    } else if (state.celula[i - 1].acsr.tipo == kAccessoryMultiPump && state.celula[i - 1].acsr.multibcs.freqnova > 1.) {
        double alf0 = state.celula[i - 1].alf;
        double bet0 = state.celula[i - 1].bet;
        state.celula[i - 1].acsr.multibcs.flui = state.celula[i - 1].flui;
        state.celula[i - 1].acsr.multibcs.fluicol = state.celula[i - 1].fluicol;
        state.celula[i - 1].acsr.multibcs.marchaMultiBcs(state.celula[i - 1].QG, state.celula[i - 1].QL, state.celula[i].presaux, tmed, alf0, bet0);
        state.celula[i - 1].acsr.dpB = state.celula[i - 1].acsr.multibcs.dpB * 98066.52;
        state.celula[i - 1].acsr.potB = state.celula[i - 1].acsr.multibcs.potBT;
        state.celula[i - 1].acsr.potBT = state.celula[i - 1].acsr.multibcs.potBT;
        state.celula[i - 1].acsr.potTermo = state.celula[i - 1].acsr.multibcs.potTermo;
        state.celula[i - 1].acsr.potTermo += state.celula[i - 1].acsr.potBT * (1. - state.celula[i - 1].acsr.multibcs.eficM / 100.) * state.celula[i - 1].acsr.multibcs.fracTermMotorEfic;
    }
}

void refreshDownstreamProductionPeriphery(const SteadyStateState &state, int i) {
    if (state.celula[i].pres < kMarchMinimumPressure)
        state.celula[i].pres = kMarchMinimumPressure;
    state.celula[i - 1].presR = state.celula[i].pres;
    if (i < state.ncel) {
        state.celula[i + 1].presL = state.celula[i].pres;
        state.celula[i + 1].presLini = state.celula[i + 1].presL;
    }
    state.celula[i].presini = state.celula[i].pres;
}

void gasLineHydrostatic(const SteadyStateState &state) {
    double pchute = state.arq.gasinj.presinj[0];
    state.celulaG[0].pres = pchute;
    double taux;
    taux = state.arq.celg[0].textern;
    state.celula[0].temp = taux;
    state.celulaG[0].flui.MasEspGas(state.celulaG[0].pres, taux);
    for (int i = 0; i < state.ncelGas; i++) {
        taux = state.arq.celg[i].textern;
        double rhog = state.celulaG[i].flui.MasEspGas(pchute, taux);
        double dxmed = 0.5 * (state.celulaG[i].dx0 + state.celulaG[i + 1].dx0);
        pchute -= ((rhog * 9.81 * sinl(state.celulaG[i].duto.teta) * dxmed) / units::kPascalPerKgfPerCm2);
        state.celulaG[i + 1].pres = pchute;
        state.celulaG[i + 1].temp = taux;
    }
}

double marchGasSteady(const SteadyStateState &state, const SteadyDependencies &dependencies, double chutemass) {
    int nvalv = state.arq.nvalvgas;
    double massGas = 0.;
    double erro = 10.;
    double erro1 = 10.;
    if (chutemass < 0) {
        for (int j = 0; j < nvalv; j++)
            massGas += state.celulaG[state.posicVGLG[j]].massfonteCH; // without a mass flow rate guess
        // at the gas-line inlet, the flow rates of the valves are summed
    } else
        massGas = chutemass;
    int itera = 0;
    double relaxa = 0.5; // relaxation of the total injection flow rate estimated at each iteration
    double presteste = -10;
    double presteste0 = -10;
    int vazBaix = 0;
    while (((erro > 0.00001 && vazBaix == 0) || erro1 > 0.00001) && itera < 600) { // convergence iteration
        presteste0 = presteste;
        if (itera > 20)
            relaxa = 0.1;
        else if (itera > 50)
            relaxa = 0.05;
        else if (itera > 100)
            relaxa = 0.01;

        state.celulaG[0].presL = state.presiniG;
        state.celulaG[0].pres = state.presiniG;
        state.celulaG[0].presini = state.presiniG;
        state.celulaG[1].presL = state.presiniG;
        state.celulaG[0].tempL = state.tempiniG;
        state.celulaG[0].temp = state.tempiniG;
        state.celulaG[1].tempL = state.tempiniG;
        state.celulaG[0].rg = state.celulaG[0].flui.MasEspGas(state.presiniG, state.tempiniG);
        state.celulaG[0].u1L = state.celulaG[0].duto.area * state.celulaG[0].rg;
        state.celulaG[0].u1LL = state.celulaG[0].u1L;
        state.celulaG[1].u1LL = state.celulaG[0].u1L;
        state.celulaG[0].VGasL = 0;
        state.celulaG[0].massfonteCH = massGas;
        state.celulaG[0].VGasR = massGas;
        state.celulaG[1].VGasL = massGas;
        for (int i = 1; i <= state.ncelGas; i++) { // march
            gaslift::updateSteadyGasPressure(dependencies.gasLift, i);            // pressure advance from one cell to the next, at the cell centre
            gaslift::updateSteadyGasTemperature(dependencies.gasLift, i);            // temperature advance from one cell to the next, cell centre
            if (isnan(state.celulaG[i].temp))
                NumError("Temperatrura na linha de servico com valor NaN");
            gaslift::computeSteadyGasFlowRate(dependencies.gasLift, dependencies.thermal, i); // if this cell's centre has a gas-lift valve, computes its flow rate
            // and takes it from the line's total flow rate
            state.celulaG[i].rg = state.celulaG[i].flui.MasEspGas(state.celulaG[i].pres, state.celulaG[i].temp);
            state.celulaG[i - 1].rgR = state.celulaG[i].rg;
            state.celulaG[i].u1L = state.celulaG[i].duto.area * state.celulaG[i].rg;
            state.celulaG[i - 1].u1R = state.celulaG[i].u1L;
            if (i < state.ncelGas)
                state.celulaG[i + 1].u1LL = state.celulaG[i].u1L;
        }
        state.celulaG[state.ncelGas].rgR = state.celulaG[state.ncelGas].rg;
        double massGas2 = massGas; // keeps the previous gas injection value
        massGas = 0;
        for (int j = 0; j < nvalv; j++)
            massGas += state.celulaG[state.posicVGLG[j]].massfonteCH; // updates the injection flow rate from
        // the flow rates computed at the valves
        itera++;
        massGas = (relaxa * massGas + (1. - relaxa) * massGas2); // relaxation of the injection flow rate estimate
        if (0.05 * state.celulaG[0].duto.area * state.celulaG[0].rg > massGas)
            vazBaix = 1;
        else
            vazBaix = 0;
        if (fabs(massGas) > 1e-15)
            erro = fabs(massGas - massGas2) / fabs(massGas); // error in the flow rate estimate
        // from one iteration to the next
        else if (fabs(massGas2) > 1e-15)
            erro = fabs(massGas - massGas2) / fabs(massGas2); // erro = erro/2.;
        else
            erro = 0.;
        presteste = state.celulaG[state.ncelGas].pres;
        erro1 = fabs(presteste - presteste0) / presteste0; // error in the pressure of the last cell
    }
    if (itera >= 600) {
        if ((*state.vg1dSP).chaverede == 0 && state.arq.AP == 0) {
            NumError("Busca de valores iniciais para calculo de zero de funcao em marchaGasPerm1 atingiu maximo de iteracoes");
            return 0.0;
        } else {
            if ((*state.vg1dSP).iterRede > 0)
                return -kSteadyConvergenceFailure;
            else
                return kSteadyConvergenceFailure;
        }
    } else
        return erro1;
}

double marchProductionSteady(const SteadyStateState &state, const SteadyDependencies &dependencies, double pressureGuess) {
    auto initialFractions = seedFirstCellVoidFraction(state, dependencies, pressureGuess);
    constexpr double initialPhaseFractionCutoff = 1e-6;
    if (fabs(initialFractions.voidFraction) < initialPhaseFractionCutoff)
        initialFractions.voidFraction = 0.;
    if (fabs(initialFractions.complementaryLiquidFraction) < initialPhaseFractionCutoff)
        initialFractions.complementaryLiquidFraction = 0.;

    initializeClosedSourceBoundary(state);
    double monitoredMassFlowRate = 1.;
    double previousMonitoredMassFlowRate = -10;
    double monitoredOutletPressure = 1.;
    double previousMonitoredOutletPressure = -10;
    state.iterperm = 0;
    const int maximumMarchPasses = state.arq.AceleraConvergPerm == 1 ? 1 : 2;

    while ((fabs(monitoredMassFlowRate - previousMonitoredMassFlowRate) / fabs(monitoredMassFlowRate) > state.arq.CriterioConvergPerm ||
            fabs(monitoredOutletPressure - previousMonitoredOutletPressure) / fabs(monitoredOutletPressure) > state.arq.CriterioConvergPerm) &&
           state.iterperm < maximumMarchPasses) {
        previousMonitoredMassFlowRate = monitoredMassFlowRate;
        previousMonitoredOutletPressure = monitoredOutletPressure;
        if (state.arq.lingas > 0 && state.arq.nvalvgas > 0 && state.networkCoupled == 1) {
            if (state.iterperm == 0)
                gaslift::initializeTubingConnectionSteady(dependencies.gasLift);
            else
                gaslift::connectTubingSteady(dependencies.gasLift);
        }

        int i;
        do {
            resetProductionMarchInlet(state, pressureGuess, initialFractions);
            if (state.celula[0].pres <= kMarchMinimumPressure ||
                (state.arq.usaTabela == 1 && (state.arq.tabent.pmin - state.celula[0].pres) > (*state.vg1dSP).localtiny))
                return -kSteadyMarchLimit;
            else if ((state.celula[0].acsr.tipo == kAccessoryInflowPerformance &&
                      (state.celula[0].acsr.ipr.Pres - state.celula[0].pres) < (*state.vg1dSP).localtiny))
                return kSteadyMarchLimit;

            if (state.arq.lingas > 0 && state.arq.nvalvgas > 0 && state.iterperm == 0 && state.monitConvPerm > 0.1) {
                withGasInletCondition(state.celulaG[0].tipoCC,
                                      [&](auto condition) { estimateValveGasPressure(state, condition); });
                gaslift::initializeSteadyValveGasFlowRate(dependencies.gasLift, 0);
            }
            i = 1;
            double abortValue;
            if (advanceProductionCells(state, dependencies, pressureGuess, i, abortValue))
                return abortValue;
        } while (i != state.ncel + 1);

        marchGasLineAndCoupleAnnulus(state, dependencies, pressureGuess);
        monitoredMassFlowRate = state.celula[state.ncel - 1].MC;
        monitoredOutletPressure = state.celula[state.ncel].pres;
        state.iterperm++;
    }

    double corrigePresF = 0.;
    if (((*state.vg1dSP).chaverede == 0 || state.noextremo == 1 || (*state.vg1dSP).chaveRedeParalela == 1) && state.arq.corrigeContSep == 1)
        corrigePresF = steadyPressureAtLastCell(state);

    state.monitConvPermBase = state.pGSup;
    return state.pGSup - (state.celula[state.ncel].pres + corrigePresF);
}

double marchReverseProductionSteady(const SteadyStateState &state, const SteadyDependencies &dependencies, double pchute) {

    double alfini = 0.;
    double betini = 0.;
    state.trocaTermicaLenta = 0.1;

    const auto initialFractions = seedFirstCellVoidFraction(state, dependencies, pchute);
    alfini = initialFractions.voidFraction;
    betini = initialFractions.complementaryLiquidFraction;
    // this march is for a source at the start of the pipe,
    // so the pipe is taken as closed and a source is placed at the centre of the
    // first cell. The flow rates at the cell's left boundary are therefore 0
    state.celula[0].tempL = state.celula[0].temp;
    state.celula[1].tempL = state.celula[0].temp;
    state.celula[0].tempini = state.celula[0].temp;

    state.celula[0].ML = 0.;
    state.celula[0].MC = 0.;
    state.celula[1].ML = 0.;
    state.celula[0].MliqiniL = 0.;
    state.celula[0].Mliqini = 0.;
    state.celula[1].MliqiniL = 0.;
    state.celula[0].MComp = 0.;
    state.celula[0].QLL = 0.;
    state.celula[0].QL = 0;
    state.celula[1].QLL = 0.;
    state.celula[0].QG = 0.;
    double masfim = 1.;
    double masfim0 = -10;
    double presteste = 1.;
    double presteste0 = -10;
    double tempteste = state.celula[0].temp;
    double tempteste0 = -1000;
    state.iterperm = 0;

    int limIter = 2; // iteration limit when convergence acceleration is off. Turning this option off
    // is not advisable: the gains are small and convergence becomes unstable, especially
    // when the branch is part of a network
    if (state.arq.AceleraConvergPerm == 1) { // convergence acceleration on
        limIter = 1;                   // usually only two march iterations are made for a given guess

    }
    // arq.CriterioConvergPerm is a march convergence criterion; it only makes sense
    // when convergence acceleration is off. Note that this convergence is not
    // the convergence of the problem itself, just a repetition of the march for a given
    // pressure or flow rate guess at the start of the pipe. What convergence really seeks is
    // the bottom-hole pressure or flow rate that satisfies the boundary conditions at the end
    // of the pipe; that is done in the search methods.
    while ((fabs(masfim - masfim0) / fabs(masfim) > state.arq.CriterioConvergPerm ||
            fabs(presteste - presteste0) / fabs(presteste) > state.arq.CriterioConvergPerm) &&
           (state.iterperm < limIter || fabs(tempteste - tempteste0) / ((tempteste) + 273) > 0.001)) {

        masfim0 = masfim;
        presteste0 = presteste;
        tempteste0 = tempteste;
        if (state.iterperm == 0 && state.arq.lingas > 0 && state.arq.nvalvgas > 0 && state.networkCoupled == 1)
            gaslift::initializeTubingConnectionSteady(dependencies.gasLift); // before the first march iteration,
        // an initial estimate of the thermal coupling between the tubing and the annulus is made,
        // when there is a gas line
        else if (state.arq.lingas > 0 && state.arq.nvalvgas > 0 && state.networkCoupled == 1)
            gaslift::connectTubingSteady(dependencies.gasLift); // thermal coupling with the pressure and temperature
        // obtained in the first march iteration
        int i;
        int corrigechute = 1;
        while (corrigechute == 1) {
            // Complete the column march or return its failure sentinel.

            // initialising the pressures and volume fractions of the first cells, cell centre
            // and cell boundary
            state.celula[0].presauxL = pchute;
            state.celula[0].presLini = pchute;
            state.celula[0].presL = pchute;
            state.celula[0].pres = pchute;
            state.celula[1].presL = pchute;
            state.celula[0].presini = pchute;
            state.celula[1].presLini = pchute;
            state.celula[0].presaux = pchute;
            state.celula[1].presauxL = pchute;

            state.celula[0].alf = alfini;
            state.celula[0].alfini = alfini;
            state.celula[0].bet = betini;
            state.celula[0].betini = betini;
            state.celula[1].alfL = state.celula[0].alf;
            state.celula[1].alfLini = state.celula[0].alf;
            state.celula[0].alfPigD = state.celula[0].alf;
            state.celula[0].alfPigDini = state.celula[0].alf;
            state.celula[0].alfPigE = state.celula[0].alf;
            state.celula[0].alfPigEini = state.celula[0].alf;
            state.celula[1].betL = state.celula[0].bet;
            state.celula[1].betLini = state.celula[0].bet;
            state.celula[0].betPigD = state.celula[0].bet;
            state.celula[0].betPigDini = state.celula[0].bet;
            state.celula[0].betPigE = state.celula[0].bet;
            state.celula[0].betPigEini = state.celula[0].bet;
            state.celula[0].betI = state.celula[0].bet;
            state.celula[1].betLI = state.celula[0].bet;
            // checks whether something is already wrong at the start of the march
            if (state.celula[0].pres <= kMarchMinimumPressure ||
                (state.arq.usaTabela == 1 && (state.arq.tabent.pmin - state.celula[0].pres) > (*state.vg1dSP).localtiny))
                return -kSteadyMarchLimit;

            if (state.arq.lingas > 0 && state.arq.nvalvgas > 0 && state.iterperm == 0)
                gaslift::initializeSteadyValveGasFlowRate(dependencies.gasLift, 0);
            i = 1;
            // start of the march proper
            double abortValue;
            if (advanceReverseProductionCells(state, dependencies, pchute, i, abortValue))
                return abortValue;
            if (i == state.ncel + 1)
                corrigechute = 0; // end of the march
        }

        masfim = state.celula[state.ncel - 1].MC; // stores the flow rate to compute the error when the
        // convergence acceleration option is off
        presteste = state.celula[state.ncel].pres; // stores the pressure to compute the error when the
        // convergence acceleration option is off
        state.iterperm++; // updates the march iteration
        if (state.iterperm > 200 && state.arq.AP == 0)
            NumError("Convergência em marchaProdPerm1 atingiu maximo de iteracoes");
        else if (state.iterperm > 200)
            return kSteadyConvergenceFailure;
        if (state.arq.tipoFluido != 10000) {
            state.celula[state.ncel].temp = state.tempRev;
            if (state.iterperm < 100) {
                int lento = 0;
                double media = 0.;
                for (int ktemp = state.ncel - 1; ktemp >= 1; ktemp--) {

                    double area = state.celula[ktemp].duto.area;
                    double ugsmed;
                    ugsmed = fabs(state.celula[ktemp].QG) / area; // gas superficial velocity
                    double ulsmed;
                    ulsmed = fabs(state.celula[ktemp].QL) / area; // liquid superficial velocity
                    if (fabs(ugsmed + ulsmed) <= state.trocaTermicaLenta)
                        lento += 1;
                    media += fabs(ugsmed + ulsmed);
                }
                media /= (state.ncel - 1);
                if (lento > 0 && lento < state.ncel) {
                    state.trocaTermicaLenta = 100.;
                }
                for (int ktemp = state.ncel - 1; ktemp >= 0; ktemp--) {
                    thermal::advanceReverseSteadyTemperature(dependencies.thermal, ktemp, 0); // advances the temperature from cell i-1 to cell i
                    // checks whether the temperature went out of bounds
                    // when working with a PVTSim table
                    if (state.arq.usaTabela == 1 && (state.celula[ktemp].temp - state.arq.tabent.tmin) < (*state.vg1dSP).localtiny)
                        state.celula[ktemp].temp = state.arq.tabent.tmin;
                    thermal::updateProductionTemperaturePeriphery(dependencies.thermal, ktemp); // just updates the left and right temperature fields
                }
            }
            tempteste = state.celula[0].temp;
        } else {
            refreshProperties(state);
            refreshSteadyThermalVelocities(state);
            computePseudoTransientTimeStep(state);
            for (int kontaPseudo = 0; kontaPseudo < 20; kontaPseudo++) {
                state.celula[0].tempini = state.celula[0].temp;
                state.celula[1].tempLini = state.celula[1].tempL;
                state.celula[1].tempL = state.celula[0].temp;
                state.celula[state.ncel].temp = state.tempRev;
                for (int i = 0; i < state.ncel; i++) {
                    state.celula[i].tempini = state.celula[i].temp;
                }
                for (int itemp = 1; itemp <= state.ncel; itemp++) {
                    thermal::computeTemperature(dependencies.thermal, itemp, state.celula[itemp].tempini, 1);
                }
                refreshProperties(state);
                computePseudoTransientTimeStep(state);
            }
        }
    }

    double corrigePresF = 0.;
    if (((*state.vg1dSP).chaverede == 0 || state.noextremo == 1 || (*state.vg1dSP).chaveRedeParalela == 1) && state.arq.corrigeContSep == 1)
        corrigePresF = steadyPressureAtLastCell(state);

    state.monitConvPermBase = state.pGSup;
    return state.pGSup - (state.celula[state.ncel].pres + corrigePresF); // if the march reached the last cell,
    // returns the difference between the upstream choke pressure and the pressure of the last cell
    // computed by the march
}

double marchProductionSteadySecondary(const SteadyStateState &state, const SteadyDependencies &dependencies, double pchute) {

    double alfini = 0.;
    double betini = 0.;

    const auto initialFractions = seedFirstCellVoidFraction(state, dependencies, pchute, DryGasFlashTarget::cellFluid);
    alfini = initialFractions.voidFraction;
    betini = initialFractions.complementaryLiquidFraction;

    // this march is for a source at the start of the pipe,
    // so the pipe is taken as closed and a source is placed at the centre of the
    // first cell. The flow rates at the cell's left boundary are therefore 0
    state.celula[0].tempL = state.celula[0].temp;
    state.celula[1].tempL = state.celula[0].temp;
    state.celula[0].tempini = state.celula[0].temp;

    state.celula[0].ML = 0.;
    state.celula[0].MC = 0.;
    state.celula[1].ML = 0.;
    state.celula[0].MliqiniL = 0.;
    state.celula[0].Mliqini = 0.;
    state.celula[1].MliqiniL = 0.;
    state.celula[0].MComp = 0.;
    state.celula[0].QLL = 0.;
    state.celula[0].QL = 0;
    state.celula[1].QLL = 0.;
    state.celula[0].QG = 0.;
    double masfim = 1.;
    double masfim0 = -10;
    double presteste = 1.;
    double presteste0 = -10;
    state.iterperm = 0;

    int limIter = 2; // iteration limit when convergence acceleration is off. Turning this option off
    // is not advisable: the gains are small and convergence becomes unstable, especially
    // when the branch is part of a network
    if (state.arq.AceleraConvergPerm == 1) { // convergence acceleration on
        limIter = 1;                   // usually only two march iterations are made for a given guess

    }
    // arq.CriterioConvergPerm is a march convergence criterion; it only makes sense
    // when convergence acceleration is off. Note that this convergence is not
    // the convergence of the problem itself, just a repetition of the march for a given
    // pressure or flow rate guess at the start of the pipe. What convergence really seeks is
    // the bottom-hole pressure or flow rate that satisfies the boundary conditions at the end
    // of the pipe; that is done in the search methods.
    while ((fabs(masfim - masfim0) / masfim > state.arq.CriterioConvergPerm ||
            fabs(presteste - presteste0) / fabs(presteste) > state.arq.CriterioConvergPerm) &&
           (state.iterperm < limIter)) {
        masfim0 = masfim;
        presteste0 = presteste;
        if (state.iterperm == 0 && state.arq.lingas > 0 && state.arq.nvalvgas > 0 && state.networkCoupled == 1)
            gaslift::initializeTubingConnectionSteady(dependencies.gasLift); // before the first march iteration,
        // an initial estimate of the thermal coupling between the tubing and the annulus is made,
        // when there is a gas line
        else if (state.arq.lingas > 0 && state.arq.nvalvgas > 0 && state.networkCoupled == 1)
            gaslift::connectTubingSteady(dependencies.gasLift); // thermal coupling with the pressure and temperature
        // obtained in the first march iteration
        int i;
        int corrigechute = 1;
        while (corrigechute == 1) {
            // Complete the column march or return its failure sentinel.

            // initialising the pressures and volume fractions of the first cells, cell centre
            // and cell boundary
            state.celula[0].presauxL = pchute;
            state.celula[0].presLini = pchute;
            state.celula[0].presL = pchute;
            state.celula[0].pres = pchute;
            state.celula[1].presL = pchute;
            state.celula[0].presini = pchute;
            state.celula[1].presLini = pchute;
            state.celula[0].presaux = pchute;
            state.celula[1].presauxL = pchute;

            state.celula[0].alf = alfini;
            state.celula[0].alfini = alfini;
            state.celula[0].bet = betini;
            state.celula[0].betini = betini;
            state.celula[1].alfL = state.celula[0].alf;
            state.celula[1].alfLini = state.celula[0].alf;
            state.celula[0].alfPigD = state.celula[0].alf;
            state.celula[0].alfPigDini = state.celula[0].alf;
            state.celula[0].alfPigE = state.celula[0].alf;
            state.celula[0].alfPigEini = state.celula[0].alf;
            state.celula[1].betL = state.celula[0].bet;
            state.celula[1].betLini = state.celula[0].bet;
            state.celula[0].betPigD = state.celula[0].bet;
            state.celula[0].betPigDini = state.celula[0].bet;
            state.celula[0].betPigE = state.celula[0].bet;
            state.celula[0].betPigEini = state.celula[0].bet;
            state.celula[0].betI = state.celula[0].bet;
            state.celula[1].betLI = state.celula[0].bet;

            // checks whether something is already wrong at the start of the march
            if (state.celula[0].pres <= kMarchMinimumPressure ||
                (state.arq.usaTabela == 1 && (state.arq.tabent.pmin - state.celula[0].presaux) > (*state.vg1dSP).localtiny))
                return -kSteadyMarchLimit;
            else if ((state.celula[0].acsr.tipo == kAccessoryInflowPerformance && (state.celula[0].acsr.ipr.Pres - state.celula[0].pres) < 1e-15)) {
                return kSteadyMarchLimit;
            } else if ((state.celula[0].acsr.tipo == kAccessoryRadialPorous && (state.celula[0].acsr.radialPoro.pRes[0] - state.celula[0].pres) < 1e-15)) {
                return kSteadyMarchLimit;
            } else if ((state.celula[0].acsr.tipo == kAccessoryPorous2D && (state.celula[0].acsr.poroso2D.dados.pRes - state.celula[0].pres) < 1e-15)) {
                return kSteadyMarchLimit;
            }
            // IniciaVazValvGasPerm estimates the flow rate through a gas-lift valve
            // before the gas line has been marched. It receives the
            // production cell index and checks whether that cell has a gas-lift valve; if it has,
            // with an injected-flow-rate condition on the gas line, it divides the injected flow rate by the number of
            // valves and gives that value to the valve of this production cell;
            // with an injection-pressure condition, it estimates the gas-line pressure
            // at the valve by hydrostatics and computes the valve's injection flow rate from it
            if (state.arq.lingas > 0 && state.arq.nvalvgas > 0 && state.iterperm == 0 && state.monitConvPerm > 0.1) {
                withGasInletCondition(state.celulaG[0].tipoCC,
                                      [&](auto condition) { estimateValveGasPressure(state, condition); });
                gaslift::initializeSteadyValveGasFlowRate(dependencies.gasLift, 0);
            }
            i = 1;
            // start of the march proper
            double abortValue;
            if (advanceProductionCellsSecondary(state, dependencies, pchute, i, abortValue))
                return abortValue;
            if (i == state.ncel + 1)
                corrigechute = 0; // end of the march
        }
        // after the production line march, the gas line is marched,
        // if there is one
        marchGasLineAndCoupleAnnulus(state, dependencies, pchute);

        masfim = state.celula[state.ncel - 1].MC; // stores the flow rate to compute the error when the
        // convergence acceleration option is off
        presteste = state.celula[state.ncel].pres; // stores the pressure to compute the error when the
        // convergence acceleration option is off
        state.iterperm++; // updates the march iteration
        if (state.iterperm > 200 && state.arq.AP == 0)
            NumError("Convergencia em marchaProdPerm2 atingiu maximo de iteracoes");
        else if (state.iterperm > 200)
            return kSteadyMarchLimit;
    }

    // in this march the condition at the end of the pipe is not the upstream choke pressure
    // but the downstream choke pressure. So the condition to converge
    // is the flow rate through the choke, given by the difference between the pressure
    // in the last cell and the downstream choke pressure. So first
    // the flow rate through the choke is computed and compared with the total mass flow rate
    // in the last cell
    double maxSup = surfaceChokeMassFlowRate(state, dependencies.thermal);
    if (fabs(masfim) > 1e-15)
        state.monitConvPermBase = fabs(masfim);
    else if (fabs(maxSup) > 1e-15)
        state.monitConvPermBase = fabs(maxSup);
    else
        state.monitConvPermBase = 1.;
    return (masfim - maxSup); // difference between the total flow rate at the left boundary of the
    // second-last cell and the flow rate through the choke. If the pressure guess is high,
    // maxSup>masfim, it returns a negative value;
    // if the bottom-hole pressure estimate is low, maxSup<masfim, it returns a positive value
}

double marchProductionPressureToPressure(const SteadyStateState &state, const SteadyDependencies &dependencies, double mchute) {

    double alfini = 0.;
    double betini = 0.;

    seedFirstCellFromFlowRateGuess(state, mchute, alfini, betini);

    state.celula[0].tempL = state.celula[0].temp;
    state.celula[1].tempL = state.celula[0].temp;
    state.celula[0].tempini = state.celula[0].temp;

    state.celula[0].ML = 0.;
    state.celula[0].MC = 0.;
    state.celula[1].ML = 0.;
    state.celula[0].MliqiniL = 0.;
    state.celula[0].Mliqini = 0.;
    state.celula[1].MliqiniL = 0.;
    state.celula[0].MComp = 0.;
    state.celula[0].QLL = 0.;
    state.celula[0].QL = 0;
    state.celula[1].QLL = 0.;
    state.celula[0].QG = 0.;

    int i;

    state.celula[0].presauxL = state.celula[0].pres;
    state.celula[0].presLini = state.celula[0].pres;
    state.celula[0].presL = state.celula[0].pres;
    state.celula[1].presL = state.celula[0].pres;
    state.celula[0].presini = state.celula[0].pres;
    state.celula[1].presLini = state.celula[0].pres;
    state.celula[0].presaux = state.celula[0].pres;
    state.celula[1].presauxL = state.celula[0].pres;

    state.celula[0].alf = alfini;
    state.celula[0].alfini = alfini;
    state.celula[0].bet = betini;
    state.celula[0].betini = betini;
    state.celula[1].alfL = state.celula[0].alf;
    state.celula[1].alfLini = state.celula[0].alf;
    state.celula[0].alfPigD = state.celula[0].alf;
    state.celula[0].alfPigDini = state.celula[0].alf;
    state.celula[0].alfPigE = state.celula[0].alf;
    state.celula[0].alfPigEini = state.celula[0].alf;
    state.celula[1].betL = state.celula[0].bet;
    state.celula[1].betLini = state.celula[0].bet;
    state.celula[0].betPigD = state.celula[0].bet;
    state.celula[0].betPigDini = state.celula[0].bet;
    state.celula[0].betPigE = state.celula[0].bet;
    state.celula[0].betPigEini = state.celula[0].bet;
    state.celula[0].betI = state.celula[0].bet;
    state.celula[1].betLI = state.celula[0].bet;

    state.iterperm = 0;
    while (state.iterperm < 3) {
        i = 1;
        while (i <= state.ncel && state.celula[i - 1].pres >= 1.) {

            advanceUpstreamSteadyPressure(state, i, 0);
            refreshUpstreamProductionPeriphery(state, i);
            if (state.arq.flashCompleto != 2)
                advanceSteadyMass(state, dependencies, i);
            else
                advanceCompositionalSteadyMass(state, dependencies, i);
            thermal::advanceSteadyTemperature(dependencies.thermal, i, 0);
            if (state.arq.usaTabela == 1 && (state.celula[i].temp - state.arq.tabent.tmin) < (*state.vg1dSP).localtiny)
                state.celula[i].temp = state.arq.tabent.tmin;
            thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
            advanceDownstreamSteadyPressure(state, i, 0);
            refreshDownstreamProductionPeriphery(state, i);
            if (state.arq.tipoFluido == 0)
                advanceSteadyMassTransfer(state, i - 1);
            else
                advanceSteadyGasMassTransfer(state, i - 1);
            if (state.arq.ordperm > 1) {
                double D0presaux = state.celula[i].presaux - state.celula[i - 1].pres;
                double D0pres = state.celula[i].pres - state.celula[i].presaux;
                double D0temp = state.celula[i].temp - state.celula[i - 1].temp;
                advanceUpstreamSteadyPressure(state, i, 1);
                refreshUpstreamProductionPeriphery(state, i);
                advanceSteadyMass(state, dependencies, i);
                thermal::advanceSteadyTemperature(dependencies.thermal, i, 1);
                if (isnan(state.celula[i].temp))
                    NumError("Temperatrura na linha de producao com valor NaN");
                advanceDownstreamSteadyPressure(state, i, 1);
                state.celula[i].pres = 0.5 * (state.celula[i].presaux + D0pres + state.celula[i].pres);
                state.celula[i].presaux = 0.5 * (state.celula[i - 1].pres + D0presaux + state.celula[i].presaux);
                state.celula[i].temp = 0.5 * (state.celula[i - 1].temp + D0temp + state.celula[i].temp);
                refreshDownstreamProductionPeriphery(state, i);
                refreshUpstreamProductionPeriphery(state, i);
                thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
                advanceSteadyMass(state, dependencies, i);
                if (state.arq.tipoFluido == 0)
                    advanceSteadyMassTransfer(state, i - 1);
                else
                    advanceSteadyGasMassTransfer(state, i - 1);
            }
            i++;
            if (state.celula[i - 1].pres <= 1)
                return -kSteadyMarchLimit;
        }

        state.iterperm++;
    }

    double corrigePresF = 0.;
    if ((*state.vg1dSP).chaverede == 0 || state.noextremo == 1 || (*state.vg1dSP).chaveRedeParalela == 1)
        corrigePresF = steadyPressureAtLastCell(state);

    state.monitConvPermBase = state.pGSup;
    return state.celula[state.ncel].pres + corrigePresF - state.pGSup;
}

double marchReverseProductionPressureToPressure(const SteadyStateState &state, const SteadyDependencies &dependencies, double mchute) {

    double alfini = 0.;
    double betini = 0.;
    state.trocaTermicaLenta = 0.05;

    seedFirstCellFromFlowRateGuess(state, mchute, alfini, betini);

    state.celula[0].tempL = state.celula[0].temp;
    state.celula[1].tempL = state.celula[0].temp;
    state.celula[0].tempini = state.celula[0].temp;

    state.celula[0].ML = 0.;
    state.celula[0].MC = 0.;
    state.celula[1].ML = 0.;
    state.celula[0].MliqiniL = 0.;
    state.celula[0].Mliqini = 0.;
    state.celula[1].MliqiniL = 0.;
    state.celula[0].MComp = 0.;
    state.celula[0].QLL = 0.;
    state.celula[0].QL = 0;
    state.celula[1].QLL = 0.;
    state.celula[0].QG = 0.;

    int i;

    state.celula[0].presauxL = state.celula[0].pres;
    state.celula[0].presLini = state.celula[0].pres;
    state.celula[0].presL = state.celula[0].pres;
    state.celula[1].presL = state.celula[0].pres;
    state.celula[0].presini = state.celula[0].pres;
    state.celula[1].presLini = state.celula[0].pres;
    state.celula[0].presaux = state.celula[0].pres;
    state.celula[1].presauxL = state.celula[0].pres;

    state.celula[0].alf = alfini;
    state.celula[0].alfini = alfini;
    state.celula[0].bet = betini;
    state.celula[0].betini = betini;
    state.celula[1].alfL = state.celula[0].alf;
    state.celula[1].alfLini = state.celula[0].alf;
    state.celula[0].alfPigD = state.celula[0].alf;
    state.celula[0].alfPigDini = state.celula[0].alf;
    state.celula[0].alfPigE = state.celula[0].alf;
    state.celula[0].alfPigEini = state.celula[0].alf;
    state.celula[1].betL = state.celula[0].bet;
    state.celula[1].betLini = state.celula[0].bet;
    state.celula[0].betPigD = state.celula[0].bet;
    state.celula[0].betPigDini = state.celula[0].bet;
    state.celula[0].betPigE = state.celula[0].bet;
    state.celula[0].betPigEini = state.celula[0].bet;
    state.celula[0].betI = state.celula[0].bet;
    state.celula[1].betLI = state.celula[0].bet;

    state.iterperm = 0;
    double tempteste = state.celula[0].temp;
    double tempteste0 = -1000;
    while (state.iterperm < 3 || fabs(tempteste - tempteste0) / ((tempteste) + 273) > 0.001) {
        i = 1;
        tempteste0 = tempteste;
        while (i <= state.ncel && state.celula[i - 1].pres >= 1.) {

            advanceUpstreamSteadyPressure(state, i, 0);
            refreshUpstreamProductionPeriphery(state, i);
            if (state.arq.flashCompleto != 2)
                advanceSteadyMass(state, dependencies, i);
            else
                advanceCompositionalSteadyMass(state, dependencies, i);
            if (isnan(state.celula[i].temp))
                NumError("Temperatrura na linha de producao com valor NaN");
            if (state.arq.usaTabela == 1 && (state.celula[i].temp - state.arq.tabent.tmin) < (*state.vg1dSP).localtiny)
                state.celula[i].temp = state.arq.tabent.tmin;
            thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
            advanceDownstreamSteadyPressure(state, i, 0);
            refreshDownstreamProductionPeriphery(state, i);
            if (state.arq.tipoFluido == 0)
                advanceSteadyMassTransfer(state, i - 1);
            else
                advanceSteadyGasMassTransfer(state, i - 1);
            if (state.arq.ordperm > 1) {
                double D0presaux = state.celula[i].presaux - state.celula[i - 1].pres;
                double D0pres = state.celula[i].pres - state.celula[i].presaux;
                double D0temp = state.celula[i].temp - state.celula[i - 1].temp;
                advanceUpstreamSteadyPressure(state, i, 1);
                refreshUpstreamProductionPeriphery(state, i);
                advanceSteadyMass(state, dependencies, i);
                advanceDownstreamSteadyPressure(state, i, 1);
                state.celula[i].pres = 0.5 * (state.celula[i].presaux + D0pres + state.celula[i].pres);
                state.celula[i].presaux = 0.5 * (state.celula[i - 1].pres + D0presaux + state.celula[i].presaux);
                state.celula[i].temp = 0.5 * (state.celula[i - 1].temp + D0temp + state.celula[i].temp);
                refreshDownstreamProductionPeriphery(state, i);
                refreshUpstreamProductionPeriphery(state, i);
                thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
                advanceSteadyMass(state, dependencies, i);
                if (state.arq.tipoFluido == 0)
                    advanceSteadyMassTransfer(state, i - 1);
                else
                    advanceSteadyGasMassTransfer(state, i - 1);
            }
            i++;
            if (state.celula[i - 1].pres <= 1)
                return -kSteadyMarchLimit;
        }

        state.iterperm++;
        if (state.iterperm > 200 && state.arq.AP == 0)
            NumError("Convergência em marchaProdPerm1 atingiu maximo de iteracoes");
        else if (state.iterperm > 200)
            return kSteadyConvergenceFailure;
        if (state.arq.tipoFluido != 10000) {
            state.celula[state.ncel].temp = state.tempRev;
            if (state.iterperm < 100) {
                int lento = 0;
                state.trocaTermicaLenta = 0;
                for (int ktemp = state.ncel - 1; ktemp >= 0; ktemp--) {

                    double area = state.celula[ktemp].duto.area;
                    double ugsmed;
                    ugsmed = fabs(state.celula[ktemp].QG) / area; // gas superficial velocity
                    double ulsmed;
                    ulsmed = fabs(state.celula[ktemp].QL) / area; // liquid superficial velocity
                    if (fabs(ugsmed + ulsmed) <= 0.1)
                        lento += 1;
                }
                if (state.iterperm > 10 && state.trocaTermicaLenta < 0.01) {
                    state.trocaTermicaLenta -= 0.01;
                    state.iterperm = 0;
                }
                for (int ktemp = state.ncel - 1; ktemp >= 0; ktemp--) {
                    thermal::advanceReverseSteadyTemperature(dependencies.thermal, ktemp, 0);
                    if (state.arq.usaTabela == 1 && (state.celula[ktemp].temp - state.arq.tabent.tmin) < (*state.vg1dSP).localtiny)
                        state.celula[ktemp].temp = state.arq.tabent.tmin;
                    thermal::updateProductionTemperaturePeriphery(dependencies.thermal, ktemp); // just updates the left and right temperature fields
                }
            }
            tempteste = state.celula[0].temp;
        } else {
            refreshProperties(state);
            refreshSteadyThermalVelocities(state);
            computePseudoTransientTimeStep(state);
            for (int kontaPseudo = 0; kontaPseudo < 20; kontaPseudo++) {
                state.celula[0].tempini = state.celula[0].temp;
                state.celula[1].tempLini = state.celula[1].tempL;
                state.celula[1].tempL = state.celula[0].temp;
                state.celula[state.ncel].temp = state.tempRev;
                for (int i = 0; i < state.ncel; i++) {
                    state.celula[i].tempini = state.celula[i].temp;
                }
                for (int itemp = 1; itemp <= state.ncel; itemp++) {
                    thermal::computeTemperature(dependencies.thermal, itemp, state.celula[itemp].tempini, 1);
                }
                refreshProperties(state);
                computePseudoTransientTimeStep(state);
            }
        }
    }
    double corrigePresF = 0.;
    if ((*state.vg1dSP).chaverede == 0 || state.noextremo == 1 || (*state.vg1dSP).chaveRedeParalela == 1)
        corrigePresF = steadyPressureAtLastCell(state);
    state.monitConvPermBase = state.pGSup;
    return state.celula[state.ncel].pres + corrigePresF - state.pGSup;
}

double marchProductionPressureToPressureSecondary(const SteadyStateState &state, const SteadyDependencies &dependencies, double mchute) {

    double alfini = 0.;
    double betini = 0.;

    if (state.celula[0].acsr.tipo == kAccessoryGasInjection) {
        state.celula[0].temp = state.celula[0].acsr.injg.temp;
        if (state.arq.flashCompleto == 2) {
            if (state.arq.tabelaDinamica == 0)
                state.celula[0].flui.atualizaPropComp(state.celula[0].pres, state.celula[0].temp);
            state.celula[0].acsr.injg.FluidoPro.atualizaPropComp(state.celula[0].pres, state.celula[0].temp, -1, NULL, NULL, state.celula[0].acsr.injg.seco);
        }
        state.celula[0].acsr.injg.QGas = mchute;
    } else if (state.celula[0].acsr.tipo == kAccessoryLiquidInjection) {
        state.celula[0].temp = state.celula[0].acsr.injl.temp;
        if (state.arq.flashCompleto == 2) {
            if (state.arq.tabelaDinamica == 0)
                state.celula[0].flui.atualizaPropComp(state.celula[0].pres, state.celula[0].temp);
            state.celula[0].acsr.injl.FluidoPro.atualizaPropComp(state.celula[0].pres, state.celula[0].temp);
        }
        state.celula[0].acsr.injl.QLiq = mchute;
    }

    if (state.celula[0].acsr.tipo == kAccessoryGasInjection) {
        if (state.celula[0].acsr.injg.seco == 1) {
            alfini = 1.;
            betini = 0.;
        } else {
            double masgas = state.celula[0].acsr.injg.VMas(state.celula[0].pres, state.celula[0].temp);
            double tit;
            double masT;
            if (state.arq.ConContEntrada != 1) {
                if (state.arq.flashCompleto != 2)
                    tit = state.celula[0].acsr.injg.FluidoPro.FracMassHidra(1., 20.);
                else
                    tit = state.celula[0].acsr.injg.FluidoPro.dStockTankVaporMassFraction;
                masT = masgas / tit;
                tit = state.celula[0].acsr.injg.FluidoPro.FracMassHidra(state.celula[0].pres, state.celula[0].temp);
            } else {
                tit = state.titE;
                masT = masgas / tit;
            }
            double qgas = masT * tit /
                          state.celula[0].acsr.injg.FluidoPro.MasEspGas(state.celula[0].pres, state.celula[0].temp);
            double qliq = masT * (1. - tit) /
                          state.celula[0].acsr.injg.FluidoPro.MasEspLiq(state.celula[0].pres, state.celula[0].temp);
            double qcomp = state.celula[0].acsr.injg.razCompGas *
                           state.celula[0].acsr.injg.QGas * state.celula[0].acsr.injg.fluidocol.MasEspFlu(1., 20.) /
                           state.celula[0].acsr.injg.fluidocol.MasEspFlu(state.celula[0].pres, state.celula[0].temp);
            qcomp /= units::kSecondsPerDay;
            if (fabs(qliq + qgas) > 1e-15)
                alfini = qgas / (qliq + qcomp + qgas);
            else
                alfini = state.titE;
            if ((fabs(qcomp) + fabs(qliq)) > 1e-15)
                betini = fabs(qcomp) / (fabs(qcomp) + fabs(qliq));
            else
                betini = 0.;
        }
    } else if (state.celula[0].acsr.tipo == kAccessoryLiquidInjection) {
        double qgas = state.celula[0].acsr.injl.QLiq * (1 - state.celula[0].acsr.injl.bet) *
                      (1. - state.celula[0].acsr.injl.FluidoPro.BSW) *
                      (state.celula[0].acsr.injl.FluidoPro.RGO -
                       state.celula[0].acsr.injl.FluidoPro.rDgD * state.celula[0].acsr.injl.FluidoPro.RS(state.celula[0].pres, state.celula[0].temp) * 6.29 / 35.31467) *
                      state.celula[0].acsr.injl.FluidoPro.Deng * kAirDensityAtStandardConditions / state.celula[0].acsr.injl.FluidoPro.MasEspGas(state.celula[0].pres, state.celula[0].temp);
        double qliq = state.celula[0].acsr.injl.QLiq * (1 - state.celula[0].acsr.injl.bet) *
                          (1. - state.celula[0].acsr.injl.FluidoPro.BSW) * state.celula[0].acsr.injl.FluidoPro.BOFunc(state.celula[0].pres, state.celula[0].temp) +
                      state.celula[0].acsr.injl.QLiq * (1 - state.celula[0].acsr.injl.bet) *
                          state.celula[0].acsr.injl.FluidoPro.BSW * state.celula[0].acsr.injl.FluidoPro.BAFunc(state.celula[0].pres, state.celula[0].temp) +
                      state.celula[0].acsr.injl.QLiq * state.celula[0].acsr.injl.bet;
        if (fabs(qliq + qgas) > 1e-15)
            alfini = fabs(qgas / (qliq + qgas));
        else
            alfini = state.titE;
        betini = state.celula[0].acsr.injl.bet;
    }

    state.celula[0].tempL = state.celula[0].temp;
    state.celula[1].tempL = state.celula[0].temp;
    state.celula[0].tempini = state.celula[0].temp;

    state.celula[0].ML = 0.;
    state.celula[0].MC = 0.;
    state.celula[1].ML = 0.;
    state.celula[0].MliqiniL = 0.;
    state.celula[0].Mliqini = 0.;
    state.celula[1].MliqiniL = 0.;
    state.celula[0].MComp = 0.;
    state.celula[0].QLL = 0.;
    state.celula[0].QL = 0;
    state.celula[1].QLL = 0.;
    state.celula[0].QG = 0.;

    int i;

    state.celula[0].presauxL = state.celula[0].pres;
    state.celula[0].presLini = state.celula[0].pres;
    state.celula[0].presL = state.celula[0].pres;
    state.celula[1].presL = state.celula[0].pres;
    state.celula[0].presini = state.celula[0].pres;
    state.celula[1].presLini = state.celula[0].pres;
    state.celula[0].presaux = state.celula[0].pres;
    state.celula[1].presauxL = state.celula[0].pres;

    state.celula[0].alf = alfini;
    state.celula[0].alfini = alfini;
    state.celula[0].bet = betini;
    state.celula[0].betini = betini;
    state.celula[1].alfL = state.celula[0].alf;
    state.celula[1].alfLini = state.celula[0].alf;
    state.celula[0].alfPigD = state.celula[0].alf;
    state.celula[0].alfPigDini = state.celula[0].alf;
    state.celula[0].alfPigE = state.celula[0].alf;
    state.celula[0].alfPigEini = state.celula[0].alf;
    state.celula[1].betL = state.celula[0].bet;
    state.celula[1].betLini = state.celula[0].bet;
    state.celula[0].betPigD = state.celula[0].bet;
    state.celula[0].betPigDini = state.celula[0].bet;
    state.celula[0].betPigE = state.celula[0].bet;
    state.celula[0].betPigEini = state.celula[0].bet;
    state.celula[0].betI = state.celula[0].bet;
    state.celula[1].betLI = state.celula[0].bet;

    state.iterperm = 0;
    while (state.iterperm < 3) {
        i = 1;
        advanceProductionCellsPressureToPressureSecondary(state, dependencies, i);
        state.iterperm++;
    }

    double maxSup;
    if (state.celula[state.ncel].pres >= state.pGSup) {
        double tESup = state.celula[state.ncel].temp;
        double alfSup = state.celula[state.ncel].alf;
        double betSup = state.celula[state.ncel].bet;

        double masentrada = state.celula[state.ncel - 1].MR;
        double massgas = state.celula[state.ncel - 1].MR - state.celula[state.ncel - 1].MliqiniR;
        double tit;
        state.presfim = state.celula[state.ncel].pres;
        state.celula[state.ncel].flui.MasEspLiq(state.celula[state.ncel].pres, state.celula[state.ncel].temp);
        tit = fabs(massgas / masentrada);

        double masChk;

        double ypres = state.pGSup / state.presfim;
        masChk = state.chokeSup.vazmassSachd(ypres, state.presfim, tESup, alfSup, betSup, tit, state.celula[state.ncel - 1].flui,
                                       state.celula[state.ncel - 1].fluicol);
        maxSup = state.chokeSup.vazmaxSachd(state.presfim, tESup, alfSup, betSup, tit, state.celula[state.ncel - 1].flui, state.celula[state.ncel - 1].fluicol);
        if (fabs(ypres) > fabs(state.chokeSup.razpres))
            maxSup = masChk;

        if (state.chokeSup.AreaGarg > (1e-3) * state.celula[state.ncel - 1].duto.area && ypres < 1.) {
            state.arq.valTempChokeJus = thermal::surfaceChokeOutletTemperature(dependencies.thermal);
        }
    } else {
        maxSup = 0.;
        state.arq.valTempChokeJus = state.celula[state.ncel].temp;
    }

    if (fabs(maxSup) > 1e-15)
        state.monitConvPermBase = fabs(maxSup);
    else
        state.monitConvPermBase = 1.;
    return maxSup - state.celula[state.ncel - 1].MR;
}

double marchProductionPressureToPressureTertiary(const SteadyStateState &state, const SteadyDependencies &dependencies, double mchute) {

    double alfini = 0.;
    double betini = 0.;

    seedFirstCellFromFlowRateGuess(state, mchute, alfini, betini);

    state.celula[0].tempL = state.celula[0].temp;
    state.celula[1].tempL = state.celula[0].temp;
    state.celula[0].tempini = state.celula[0].temp;

    state.celula[0].ML = 0.;
    state.celula[0].MC = 0.;
    state.celula[1].ML = 0.;
    state.celula[0].MliqiniL = 0.;
    state.celula[0].Mliqini = 0.;
    state.celula[1].MliqiniL = 0.;
    state.celula[0].MComp = 0.;
    state.celula[0].QLL = 0.;
    state.celula[0].QL = 0;
    state.celula[1].QLL = 0.;
    state.celula[0].QG = 0.;

    int i;

    state.celula[0].presauxL = state.celula[0].pres;
    state.celula[0].presLini = state.celula[0].pres;
    state.celula[0].presL = state.celula[0].pres;
    state.celula[1].presL = state.celula[0].pres;
    state.celula[0].presini = state.celula[0].pres;
    state.celula[1].presLini = state.celula[0].pres;
    state.celula[0].presaux = state.celula[0].pres;
    state.celula[1].presauxL = state.celula[0].pres;

    state.celula[0].alf = alfini;
    state.celula[0].alfini = alfini;
    state.celula[0].bet = betini;
    state.celula[0].betini = betini;
    state.celula[1].alfL = state.celula[0].alf;
    state.celula[1].alfLini = state.celula[0].alf;
    state.celula[0].alfPigD = state.celula[0].alf;
    state.celula[0].alfPigDini = state.celula[0].alf;
    state.celula[0].alfPigE = state.celula[0].alf;
    state.celula[0].alfPigEini = state.celula[0].alf;
    state.celula[1].betL = state.celula[0].bet;
    state.celula[1].betLini = state.celula[0].bet;
    state.celula[0].betPigD = state.celula[0].bet;
    state.celula[0].betPigDini = state.celula[0].bet;
    state.celula[0].betPigE = state.celula[0].bet;
    state.celula[0].betPigEini = state.celula[0].bet;
    state.celula[0].betI = state.celula[0].bet;
    state.celula[1].betLI = state.celula[0].bet;

    state.iterperm = 0;
    while (state.iterperm < 3) {
        i = 1;
        while (i <= state.ncel && state.celula[i - 1].pres >= 1.) {

            advanceUpstreamSteadyPressure(state, i, 0);
            refreshUpstreamProductionPeriphery(state, i);
            if (state.arq.flashCompleto != 2)
                advanceSteadyMass(state, dependencies, i);
            else
                advanceCompositionalSteadyMass(state, dependencies, i);
            thermal::advanceSteadyTemperature(dependencies.thermal, i, 0);
            if (isnan(state.celula[i].temp))
                NumError("Temperatrura na linha de producao com valor NaN");
            if (state.arq.usaTabela == 1 && (state.celula[i].temp - state.arq.tabent.tmin) < (*state.vg1dSP).localtiny)
                state.celula[i].temp = state.arq.tabent.tmin;
            thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
            advanceDownstreamSteadyPressure(state, i, 0);
            refreshDownstreamProductionPeriphery(state, i);
            if (state.arq.tipoFluido == 0)
                advanceSteadyMassTransfer(state, i - 1);
            else
                advanceSteadyGasMassTransfer(state, i - 1);
            if (state.arq.ordperm > 1) {
                double D0presaux = state.celula[i].presaux - state.celula[i - 1].pres;
                double D0pres = state.celula[i].pres - state.celula[i].presaux;
                double D0temp = state.celula[i].temp - state.celula[i - 1].temp;
                advanceUpstreamSteadyPressure(state, i, 1);
                refreshUpstreamProductionPeriphery(state, i);
                advanceSteadyMass(state, dependencies, i);
                thermal::advanceSteadyTemperature(dependencies.thermal, i, 1);
                advanceDownstreamSteadyPressure(state, i, 1);
                state.celula[i].pres = 0.5 * (state.celula[i].presaux + D0pres + state.celula[i].pres);
                state.celula[i].presaux = 0.5 * (state.celula[i - 1].pres + D0presaux + state.celula[i].presaux);
                state.celula[i].temp = 0.5 * (state.celula[i - 1].temp + D0temp + state.celula[i].temp);
                refreshDownstreamProductionPeriphery(state, i);
                refreshUpstreamProductionPeriphery(state, i);
                thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
                advanceSteadyMass(state, dependencies, i);
                if (state.arq.tipoFluido == 0)
                    advanceSteadyMassTransfer(state, i - 1);
                else
                    advanceSteadyGasMassTransfer(state, i - 1);
            }

            i++;
            if (state.celula[i - 1].pres <= state.pGSup)
                return -kSteadyMarchLimit;
        }
        state.iterperm++;
    }

    state.monitConvPermBase = 1.;
    return 0. - state.celula[state.ncel - 1].MR;
}

double marchGasSteadySecondary(const SteadyStateState &state, const SteadyDependencies &dependencies, double pchute, double chutemass) {
    state.celulaG[0].presL = pchute;
    state.celulaG[0].pres = pchute;
    state.celulaG[0].presini = pchute;
    state.celulaG[1].presL = pchute;
    state.celulaG[0].tempL = state.tempiniG;
    state.celulaG[0].temp = state.tempiniG;
    state.celulaG[1].tempL = state.tempiniG;
    state.celulaG[0].rg = state.celulaG[0].flui.MasEspGas(pchute, state.tempiniG);
    state.celulaG[0].u1L = state.celulaG[0].duto.area * state.celulaG[0].rg;
    state.celulaG[0].u1LL = state.celulaG[0].u1L;
    state.celulaG[1].u1LL = state.celulaG[0].u1L;
    state.celulaG[0].VGasL = 0.;
    if (chutemass < 0) // if no chutemass is given in the parameter list,
                       // the JSON's gas injection value is used
        state.celulaG[0].massfonteCH = state.arq.gasinj.vazgas[0] * state.celulaG[0].flui.MasEspGas(1., 15.6) / units::kSecondsPerDay;
    else
        state.celulaG[0].massfonteCH = chutemass * state.celulaG[0].flui.MasEspGas(1., 15.6) / units::kSecondsPerDay;
    state.celulaG[0].VGasR = state.celulaG[0].massfonteCH;
    state.celulaG[1].VGasL = state.celulaG[0].massfonteCH;

    for (int i = 1; i <= state.ncelGas; i++) { // march along the service line
        gaslift::updateSteadyGasPressure(dependencies.gasLift, i);            // pressure advance from one cell to the next, at the cell centre
        gaslift::updateSteadyGasTemperature(dependencies.gasLift, i);            // temperature advance from one cell to the next, cell centre
        if (isnan(state.celulaG[i].temp))
            NumError("Temperatrura na linha de servico com valor NaN");
        gaslift::computeSteadyGasFlowRate(dependencies.gasLift, dependencies.thermal, i); // if this cell's centre has a gas-lift valve, computes its flow rate
        // and takes it from the line's total flow rate
        state.celulaG[i].rg = state.celulaG[i].flui.MasEspGas(state.celulaG[i].pres, state.celulaG[i].temp);
        state.celulaG[i - 1].rgR = state.celulaG[i].rg;
        state.celulaG[i].u1L = state.celulaG[i].duto.area * state.celulaG[i].rg;
        state.celulaG[i - 1].u1R = state.celulaG[i].u1L;
        if (i < state.ncelGas)
            state.celulaG[i + 1].u1LL = state.celulaG[i].u1L;
    }
    state.celulaG[state.ncelGas].rgR = state.celulaG[state.ncelGas].rg;

    int nvalv = state.arq.nvalvgas;
    double mastot = 0.;
    for (int j = 0; j < nvalv; j++)
        mastot += state.celulaG[state.posicVGLG[j]].massfonteCH;
    return mastot - state.celulaG[0].massfonteCH; // difference between the sum of the valve flow rates
    // and the line's injection flow rate
}

double marchGasSteadyTertiary(const SteadyStateState &state, const SteadyDependencies &dependencies, double pchute) {
    state.celulaG[0].presL = pchute; // pressure downstream of the injection choke
    state.celulaG[0].pres = pchute;
    state.celulaG[0].presini = pchute;
    state.celulaG[1].presL = pchute;
    state.celulaG[0].tempL = state.tempiniG;
    state.celulaG[0].temp = state.tempiniG;
    state.celulaG[1].tempL = state.tempiniG;
    state.celulaG[0].rg = state.celulaG[0].flui.MasEspGas(pchute, state.tempiniG);
    state.celulaG[0].u1L = state.celulaG[0].duto.area * state.celulaG[0].rg;
    state.celulaG[0].u1LL = state.celulaG[0].u1L;
    state.celulaG[1].u1LL = state.celulaG[0].u1L;
    state.celulaG[0].VGasL = 0.;
    state.chokeInj.presGarg = pchute;
    double chutemass = state.chokeInj.massica(); // line injection flow rate obtained from the
    // injection choke's mass flow rate
    state.celulaG[0].massfonteCH = chutemass;
    state.celulaG[0].VGasR = state.celulaG[0].massfonteCH;
    state.celulaG[1].VGasL = state.celulaG[0].massfonteCH;

    for (int i = 1; i <= state.ncelGas; i++) { // march along the gas line
        gaslift::updateSteadyGasPressure(dependencies.gasLift, i);            // pressure advance from one cell to the next, at the cell centre
        gaslift::updateSteadyGasTemperature(dependencies.gasLift, i);            // temperature advance from one cell to the next, cell centre
        if (isnan(state.celulaG[i].temp))
            NumError("Temperatura na linha de servico com valor NaN");
        gaslift::computeSteadyGasFlowRate(dependencies.gasLift, dependencies.thermal, i); // if this cell's centre has a gas-lift valve, computes its flow rate
        // and takes it from the line's total flow rate
        state.celulaG[i].rg = state.celulaG[i].flui.MasEspGas(state.celulaG[i].pres, state.celulaG[i].temp);
        state.celulaG[i - 1].rgR = state.celulaG[i].rg;
        state.celulaG[i].u1L = state.celulaG[i].duto.area * state.celulaG[i].rg;
        state.celulaG[i - 1].u1R = state.celulaG[i].u1L;
        if (i < state.ncelGas)
            state.celulaG[i + 1].u1LL = state.celulaG[i].u1L;
    }
    state.celulaG[state.ncelGas].rgR = state.celulaG[state.ncelGas].rg;

    int nvalv = state.arq.nvalvgas;
    double mastot = 0.;
    for (int j = 0; j < nvalv; j++)
        mastot += state.celulaG[state.posicVGLG[j]].massfonteCH;
    return mastot - chutemass; // difference between the sum of the valve flow rates
    // and the line's injection flow rate
}

double marchInjectionSteady(const SteadyStateState &state, const SteadyDependencies &dependencies, double chute) {

    if (state.arq.flashCompleto < 1)
        state.celula[0].temp = state.celula[0].acsr.injl.temp;
    else
        state.celula[0].temp = state.celula[0].acsr.injg.temp;
    double alfini = 0.;
    double betini = 1.;
    double delp = 0.;
    if (state.arq.condpocinj.CC == 1 || state.arq.condpocinj.CC == 2 || state.arq.condpocinj.CC == 3) {
        if ((state.chokeSup.AreaGarg / state.chokeSup.AreaTub) >= 0.6) {
            if (state.arq.flashCompleto < 1) {
                state.celula[0].acsr.injl.QLiq = chute;
            } else {
                state.celula[0].acsr.injg.QGas = chute;
                if (state.celula[0].acsr.injg.seco == 1) {
                    alfini = 1.;
                    betini = 0.;
                } else {
                    if (state.arq.flashCompleto == 2) {
                        if (state.arq.tabelaDinamica == 0)
                            state.celula[0].flui.atualizaPropComp(state.pGSup, state.celula[0].acsr.injg.temp, -1, NULL, NULL, state.arq.pocinjec);
                        state.celula[0].acsr.injg.FluidoPro.atualizaPropComp(state.pGSup, state.celula[0].acsr.injg.temp, -1, NULL, NULL, state.arq.pocinjec);
                    }
                    double masgas = state.celula[0].acsr.injg.VMas(state.pGSup, state.celula[0].acsr.injg.temp);
                    double tit;
                    if (state.arq.flashCompleto != 2)
                        tit = state.celula[0].acsr.injg.FluidoPro.FracMassHidra(1., 20.);
                    else
                        tit = state.celula[0].acsr.injg.FluidoPro.dStockTankVaporMassFraction;
                    double masT = masgas / tit;
                    tit = state.celula[0].acsr.injg.FluidoPro.FracMassHidra(state.pGSup, state.celula[0].acsr.injg.temp);
                    double qgas = masT * tit /
                                  state.celula[0].acsr.injg.FluidoPro.MasEspGas(state.pGSup, state.celula[0].acsr.injg.temp);
                    double qliq = masT * (1. - tit) /
                                  state.celula[0].acsr.injg.FluidoPro.MasEspLiq(state.pGSup, state.celula[0].acsr.injg.temp);
                    alfini = qgas / (qliq + qgas);
                    betini = 0.;
                }
            }
        } else {
            if (state.arq.flashCompleto < 1) {
                state.celula[0].acsr.injl.QLiq = chute;
                delp = (1 / (state.celula[0].fluicol.MasEspFlu(state.pGSup, state.celula[0].acsr.injl.temp) * state.chokeSup.cdchk * 2.)) * pow((chute * state.celula[0].fluicol.MasEspFlu(1.01, 15.) / units::kSecondsPerDay) / (state.chokeSup.AreaGarg), 2.) / units::kPascalPerKgfPerCm2;
            } else {
                state.celula[0].acsr.injg.QGas = chute;
                if (state.arq.flashCompleto == 2) {
                    if (state.arq.tabelaDinamica == 0)
                        state.celula[0].flui.atualizaPropComp(state.pGSup, state.celula[0].acsr.injg.temp, -1, NULL, NULL, state.arq.pocinjec);
                    state.celula[0].acsr.injg.FluidoPro.atualizaPropComp(state.pGSup, state.celula[0].acsr.injg.temp, -1, NULL, NULL, state.arq.pocinjec);
                }
                double rhogstd = state.celula[0].flui.Deng * kAirDensityAtStandardConditions;
                delp = (1 / (state.celula[0].flui.MasEspGas(state.pGSup, state.celula[0].acsr.injg.temp) * state.chokeSup.cdchk * 2.)) * pow((chute * rhogstd / units::kSecondsPerDay) / (state.chokeSup.AreaGarg), 2.) / units::kPascalPerKgfPerCm2;
                if (state.celula[0].acsr.injg.seco == 1) {
                    alfini = 1.;
                    betini = 0.;
                } else {
                    double masgas = state.celula[0].acsr.injg.VMas(state.pGSup, state.celula[0].acsr.injg.temp);
                    double tit;
                    if (state.arq.flashCompleto < 2)
                        tit = state.celula[0].acsr.injg.FluidoPro.FracMassHidra(1., 20.);
                    else
                        tit = state.celula[0].acsr.injg.FluidoPro.dStockTankVaporMassFraction;
                    double masT = masgas / tit;
                    tit = state.celula[0].acsr.injg.FluidoPro.FracMassHidra(state.pGSup, state.celula[0].acsr.injg.temp);
                    double qgas = masT * tit /
                                  state.celula[0].acsr.injg.FluidoPro.MasEspGas(state.pGSup, state.celula[0].acsr.injg.temp);
                    double qliq = masT * (1. - tit) /
                                  state.celula[0].acsr.injg.FluidoPro.MasEspLiq(state.pGSup, state.celula[0].acsr.injg.temp);
                    alfini = qgas / (qliq + qgas);
                    betini = 0.;
                }
            }
        }
    }
    state.celula[0].tempL = state.celula[0].temp;
    state.celula[1].tempL = state.celula[0].temp;
    state.celula[0].tempini = state.celula[0].temp;

    state.celula[0].ML = 0.;
    state.celula[0].MC = 0.;
    state.celula[1].ML = 0.;
    state.celula[0].MliqiniL = 0.;
    state.celula[0].Mliqini = 0.;
    state.celula[1].MliqiniL = 0.;
    state.celula[0].QLL = 0.;
    state.celula[0].QL = 0;
    state.celula[1].QLL = 0.;
    state.celula[0].QG = 0.;
    if (state.arq.condpocinj.CC == 0 || state.arq.condpocinj.CC == 5) {
        state.pGSup = chute;
    }
    state.iterperm = 0;

    double masfim = 0.;

    int i;
    int corrigechute = 1;
    while (corrigechute == 1) {
        state.celula[0].presauxL = state.pGSup - delp;
        state.celula[0].presLini = state.pGSup - delp;
        state.celula[0].presL = state.pGSup - delp;
        state.celula[0].pres = state.pGSup - delp;
        state.celula[1].presL = state.pGSup - delp;
        state.celula[0].presini = state.pGSup - delp;
        state.celula[1].presLini = state.pGSup - delp;
        state.celula[0].presaux = state.pGSup - delp;
        state.celula[1].presauxL = state.pGSup - delp;
        state.celula[0].alf = alfini;
        state.celula[0].alfini = alfini;
        state.celula[0].bet = betini;
        state.celula[0].betini = betini;
        state.celula[1].alfL = state.celula[0].alf;
        state.celula[1].alfLini = state.celula[0].alf;
        state.celula[0].alfPigD = state.celula[0].alf;
        state.celula[0].alfPigDini = state.celula[0].alf;
        state.celula[0].alfPigE = state.celula[0].alf;
        state.celula[0].alfPigEini = state.celula[0].alf;
        state.celula[1].betL = state.celula[0].bet;
        state.celula[1].betLini = state.celula[0].bet;
        state.celula[0].betPigD = state.celula[0].bet;
        state.celula[0].betPigDini = state.celula[0].bet;
        state.celula[0].betPigE = state.celula[0].bet;
        state.celula[0].betPigEini = state.celula[0].bet;
        state.celula[0].betI = state.celula[0].bet;
        state.celula[1].betLI = state.celula[0].bet;
        i = 1;
        while (i <= state.ncel && state.celula[i - 1].pres >= 1. && masfim >= -(*state.vg1dSP).localtiny) {

            advanceUpstreamSteadyPressure(state, i, 0);
            refreshUpstreamProductionPeriphery(state, i);
            if (state.arq.flashCompleto != 2)
                advanceSteadyMass(state, dependencies, i);
            else
                advanceCompositionalSteadyMass(state, dependencies, i);
            thermal::advanceSteadyTemperature(dependencies.thermal, i, 0);
            thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
            advanceDownstreamSteadyPressure(state, i, 0);
            refreshDownstreamProductionPeriphery(state, i);
            advanceSteadyMassTransfer(state, i - 1);
            if (state.arq.ordperm > 1) { // second-order correction
                double D0presaux = state.celula[i].presaux - state.celula[i - 1].pres;
                double D0pres = state.celula[i].pres - state.celula[i].presaux;
                double D0temp = state.celula[i].temp - state.celula[i - 1].temp;
                advanceUpstreamSteadyPressure(state, i, 1);
                refreshUpstreamProductionPeriphery(state, i);
                advanceSteadyMass(state, dependencies, i);
                thermal::advanceSteadyTemperature(dependencies.thermal, i, 1);
                advanceDownstreamSteadyPressure(state, i, 1);
                state.celula[i].pres = 0.5 * (state.celula[i].presaux + D0pres + state.celula[i].pres);
                state.celula[i].presaux = 0.5 * (state.celula[i - 1].pres + D0presaux + state.celula[i].presaux);
                state.celula[i].temp = 0.5 * (state.celula[i - 1].temp + D0temp + state.celula[i].temp);
                refreshDownstreamProductionPeriphery(state, i);
                refreshUpstreamProductionPeriphery(state, i);
                thermal::updateProductionTemperaturePeriphery(dependencies.thermal, i);
                advanceSteadyMass(state, dependencies, i);
                advanceSteadyMassTransfer(state, i - 1);
            }
            masfim += (state.celula[i - 1].fontemassCR + state.celula[i - 1].fontemassLR + state.celula[i - 1].fontemassGR);
            i++;
            if (state.celula[i - 1].pres <= 1 || (state.celula[i - 1].acsr.tipo == kAccessoryInflowPerformance && (state.celula[i - 1].acsr.ipr.Pres - state.celula[i - 1].pres) > -(*state.vg1dSP).localtiny))
                return -kSteadyMarchLimit;
            else if (i < (state.ncel + 1) && masfim < -(*state.vg1dSP).localtiny)
                return kSteadyMarchLimit;
        }
        if (i == state.ncel + 1)
            corrigechute = 0;
    }
    sources::renewSourceTerms(dependencies.sources, state.ncel);
    masfim += (state.celula[state.ncel].fontemassCR + state.celula[state.ncel].fontemassLR + state.celula[state.ncel].fontemassGR);

    if (state.arq.condpocinj.CC != 3 && state.arq.condpocinj.CC != 5)
        return masfim;
    else
        return state.arq.condpocinj.presfundo - state.celula[state.ncel].pres;
}

double reverseHydrostatic(const SteadyStateState &state, double hol, double vaz, double vazG) {
    double pchute = state.pGSup;
    double taux;
    state.celula[state.ncel].pres = pchute;
    double j = 0.;
    double rmis = 0.;
    double f1 = 0.;
    for (int i = state.ncel; i > 0; i--) {
        if (vaz > 0. || vazG > 0.) {
            taux = state.arq.celp[0].textern;
            double bet = 0.;
            double visC = state.celula[i].fluicol.VisFlu(pchute, taux);
            double visP = state.celula[i].flui.ViscOleo(pchute, taux);
            double visG = state.celula[i].flui.ViscGas(pchute, taux);
            double visMis = (1 - bet) * visP + bet * visC;
            double rC = state.celula[i].fluicol.MasEspFlu(pchute, taux);
            double rP = state.celula[i].flui.MasEspLiq(pchute, taux);
            double rG = state.celula[i].flui.MasEspGas(pchute, taux);
            rmis = (1 - bet) * rP + bet * rC;
            double rlpA = state.celula[i].flui.MasEspLiq(1., 15.);
            double rlcA = state.celula[i].fluicol.MasEspFlu(1.001, 15.);
            double massicC = rlcA * vaz * bet;
            double massic = rlpA * vaz * (1. - bet);
            double Rhogs = state.celula[i].flui.Deng * kAirDensityAtStandardConditions;
            double Rhols = (1000 * 141.5 / (131.5 + state.celula[i].flui.API)) * (1 - state.celula[i].flui.BSW) + 1000. * state.celula[i].flui.Denag * state.celula[i].flui.BSW;
            double multiplicador = (Rhols + state.celula[i].flui.RGO * Rhogs * (1 - state.celula[i].flui.BSW));
            massic = 1 * vaz * (1. - bet) * multiplicador;
            double fracmasshidra = state.celula[i].flui.FracMassHidra(pchute, taux);
            double massicP = (1. - fracmasshidra) * massic;
            double massicG = fracmasshidra * massic + vazG * Rhogs;
            j = (massicP / rP + massicC / rC + massicG / rG) / state.celula[i].duto.area;
            double alfmis = (massicG / rG) / (massicP / rP + massicC / rC + massicG / rG);
            rmis = (1 - alfmis) * rmis + alfmis * rG;
            visMis = (1 - alfmis) * visMis + alfmis * visG;
            double re;
            if (state.celula[i].duto.revest == 0)
                re = state.celula[0].Rey(state.celula[i].duto.a, j, rmis, visMis);
            else {
                double dhid = 4 * state.celula[i].duto.area / state.celula[0].duto.peri;
                re = state.celula[i].Rey(dhid, j, rmis, visMis);
            }
            f1 = state.celula[i].fric(re, state.celula[0].duto.rug / state.celula[0].duto.a);
        }
        double perdafric = (f1 * rmis * j * fabs(j) / 2.) * state.celula[i].duto.peri / state.celula[i].duto.area;
        taux = state.arq.celp[i].textern;
        double rhol = state.celula[i].flui.MasEspLiq(pchute, taux);
        double rhog = state.celula[i].flui.MasEspGas(pchute, taux);
        double alfa = 1. - hol;
        double rhomix = (1. - alfa) * rhol + alfa * rhog;
        double dxmed = 0.5 * (state.celula[i].dx + state.celula[i - 1].dx);
        pchute += ((rhomix * 9.81 * sin(state.celula[i].duto.teta) * dxmed + perdafric * dxmed) / units::kPascalPerKgfPerCm2);
        if (state.celula[i - 1].acsr.tipo == 7)
            pchute -= state.celula[i - 1].acsr.delp;
        if (state.celula[i - 1].acsr.tipo == kAccessoryInflowPerformance && (state.celula[i - 1].acsr.ipr.Pres - pchute) < (*state.vg1dSP).localtiny)
            pchute = 0.99 * state.celula[i - 1].acsr.ipr.Pres;
        if (state.celula[i - 1].acsr.tipo == kAccessoryRadialPorous && (state.celula[i - 1].acsr.radialPoro.pRes[0] - pchute) < (*state.vg1dSP).localtiny)
            pchute = 0.99 * state.celula[i - 1].acsr.radialPoro.pRes[0];
        if (state.celula[i - 1].acsr.tipo == kAccessoryPorous2D && (state.celula[i - 1].acsr.poroso2D.dados.pRes - pchute) < (*state.vg1dSP).localtiny)
            pchute = 0.99 * state.celula[i - 1].acsr.poroso2D.dados.pRes;

        state.celula[i - 1].acsr.dpB = 0.;
        if (state.celula[i - 1].acsr.tipo == kAccessoryPump && state.celula[i - 1].acsr.bcs.freqnova > 1. && vaz >= 0.) {
            double vazmix = j * state.celula[i - 1].dutoL.area;
            double rhomis = state.celula[i - 1].flui.MasEspLiq(pchute, taux);
            double vismis = state.celula[i - 1].flui.ViscOleo(pchute, taux);
            vazmix *= (86400 / 0.1589876);
            state.celula[i - 1].acsr.bcs.NovaVis(vismis, rhomis, vazmix);
            state.celula[i - 1].acsr.dpB = 0.3048 * state.celula[i - 1].acsr.bcs.Hvis * rhomis * kGravity;
        }
        if (state.celula[i - 1].acsr.tipo == kAccessoryMultiPump && state.celula[i - 1].acsr.multibcs.freqnova > 1. && vaz >= 0.) {
            double alf0 = state.celula[i - 1].alf;
            double bet0 = state.celula[i - 1].bet;
            state.celula[i - 1].acsr.multibcs.flui = state.celula[i - 1].flui;
            state.celula[i - 1].acsr.multibcs.fluicol = state.celula[i - 1].fluicol;
            state.celula[i - 1].acsr.multibcs.marchaMultiBcs(state.celula[i - 1].QG, state.celula[i - 1].QL,
                                                       pchute, taux, alf0, bet0);
            state.celula[i - 1].acsr.dpB = state.celula[i - 1].acsr.multibcs.dpB * 98066.52;
        }
        pchute -= state.celula[i - 1].acsr.dpB / units::kPascalPerKgfPerCm2;
        state.celula[i - 1].pres = pchute;
    }
    return pchute;
}

double reverseInjectionHydrostatic(const SteadyStateState &state, double hol, double vaz) {
    double pchute = 0.;
    if (state.arq.condpocinj.presfundo > 1e-5)
        pchute = state.arq.condpocinj.presfundo;
    else if (state.celula[state.ncel].acsr.tipo == kAccessoryInflowPerformance)
        pchute = state.celula[state.ncel].acsr.ipr.Pres;
    else
        NumError("Sem pressao no fim do tramo e sem IPR-metodo hidroreversoInj");
    double taux;
    double rmis = 0.;
    double j = 0.;
    double f1 = 0.;

    if (vaz > 0.) {
        taux = state.arq.celp[0].textern;
        state.celula[state.ncel].pres = pchute;
        double visC = state.celula[0].acsr.injl.fluidocol.VisFlu(pchute, taux);
        double visMis = visC;
        double rC = state.celula[0].acsr.injl.fluidocol.MasEspFlu(pchute, taux);
        rmis = rC;
        double rlcA = state.celula[0].acsr.injl.fluidocol.MasEspFlu(1.001, 15.);
        double massicC = rlcA * vaz;
        j = (massicC / rC) / state.celula[0].duto.area;
        double re;
        if (state.celula[0].duto.revest == 0)
            re = state.celula[0].Rey(state.celula[0].duto.a, j, rmis, visMis);
        else {
            double dhid = 4 * state.celula[0].duto.area / state.celula[0].duto.peri;
            re = state.celula[0].Rey(dhid, j, rmis, visMis);
        }
        f1 = state.celula[0].fric(re, state.celula[0].duto.rug / state.celula[0].duto.a);
    }
    double perdafric = (f1 * rmis * j * fabs(j) / 2.) * state.celula[0].duto.peri / state.celula[0].duto.area;
    for (int i = state.ncel; i > 0; i--) {
        taux = state.arq.celp[i].textern;
        double rhol = state.celula[i].fluicol.MasEspFlu(pchute, taux);
        double rhog = 0.;
        double alfa = 1. - hol;
        double rhomix = (1. - alfa) * rhol + alfa * rhog;
        double dxmed = 0.5 * (state.celula[i].dx + state.celula[i - 1].dx);
        pchute += ((rhomix * 9.81 * sin(state.celula[i].duto.teta) * dxmed + perdafric * dxmed) / units::kPascalPerKgfPerCm2);
        if (state.celula[i - 1].acsr.tipo == 7)
            pchute -= state.celula[i - 1].acsr.delp;
        if (state.celula[i - 1].acsr.tipo == kAccessoryInflowPerformance && (state.celula[i - 1].acsr.ipr.Pres - pchute) < (*state.vg1dSP).localtiny)
            pchute = 0.99 * state.celula[i - 1].acsr.ipr.Pres;
        state.celula[i - 1].pres = pchute;
    }
    return pchute;
}

double secondaryBranchHydrostatic(const SteadyStateState &state, double titulo) {
    double pchute;
    if (state.arq.ConContEntrada == 1)
        pchute = state.arq.CCPres.pres[0];
    else
        pchute = state.celula[0].pres;
    double taux;
    double bet;
    if (state.arq.ConContEntrada == 1)
        bet = state.arq.CCPres.bet[0];
    else
        bet = state.celula[0].bet;
    state.celula[0].bet = bet;
    taux = state.arq.celp[0].textern;
    double titRef = state.celula[0].flui.FracMassHidra(pchute, taux);
    if (state.arq.ConContEntrada == 1)
        state.celula[0].pres = state.arq.CCPres.pres[0];
    state.celula[0].temp = taux;
    double rhol = state.celula[0].flui.MasEspLiq(state.celula[0].pres, taux);
    double rhoc = state.celula[0].fluicol.MasEspFlu(state.celula[0].pres, taux);
    double rhog = state.celula[0].flui.MasEspGas(state.celula[0].pres, taux);
    double titEntra;
    if (state.arq.ConContEntrada == 1)
        titEntra = state.arq.CCPres.tit[0];
    else
        titEntra = titulo;
    state.celula[0].alf = titEntra * (rhol * (1. - bet) + rhoc * bet) / (rhog * (1. - titEntra) + titEntra * (rhol * (1. - bet) + rhoc * bet));
    for (int i = 0; i < state.ncel; i++) {
        taux = state.arq.celp[i].textern;
        rhol = state.celula[i].flui.MasEspLiq(pchute, taux);
        rhoc = state.celula[i].fluicol.MasEspFlu(pchute, taux);
        rhog = state.celula[i].flui.MasEspGas(pchute, taux);
        double tit0 = state.celula[i].flui.FracMassHidra(pchute, taux);
        double delTit = tit0 - titRef;
        double novoTit = titulo + delTit * (titulo / titRef);
        double alfa = novoTit * (rhol * (1. - bet) + rhoc * bet) / (rhog * (1. - novoTit) + novoTit * (rhol * (1. - bet) + rhoc * bet));
        state.celula[i + 1].alf = alfa;
        state.celula[i + 1].bet = bet;

        double rhomix = (1. - alfa) * ((1. - bet) * rhol + bet * rhoc) + alfa * rhog;
        double dxmed = 0.5 * (state.celula[i].dx + state.celula[i + 1].dx);
        pchute -= ((rhomix * 9.81 * sin(state.celula[i].duto.teta) * dxmed) / units::kPascalPerKgfPerCm2);
        state.celula[i + 1].pres = pchute;
        state.celula[i + 1].temp = taux;
    }
    return pchute;
}

}  // namespace sisprod::steady
