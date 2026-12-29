#include "DriftFluxClosure.h"
#include "SisProd.h"
#include "FA_Hidratos.h"
#include "FA_Hidratos_Servico.h"
#include "SisProdConstants.h"
#include "SisProdGasLift.h"
#include "SisProdSources.h"
#include "SisProdSteadyState.h"
#include "SisProdSteadyStateSearch.h"
#include "SisProdTransient.h"
#include "SisProdFluidTracking.h"
#include "SisProdThermal.h"
#include "SisProdTrendOutput.h"
#include <stdexcept>

using namespace sisprod;

struct SProd::SteadyCallState {
    driftflux::coefficient::ClosureState closure;
    sources::SourceState sources;
    thermal::ThermalState thermal;
    gaslift::GasLiftState gasLift;
    steady::SteadyStateSearchState search;

    thermal::ThermalDependencies thermalDependencies() const { return {sources, closure}; }
    steady::SteadyDependencies dependencies(const thermal::ThermalDependencies &thermalModels) const {
        return {sources, closure, thermal, thermalModels, gasLift, search};
    }
};

struct SProd::TransientCallState {
    driftflux::coefficient::ClosureState closure;
    sources::SourceState sources;
    thermal::ThermalState thermal;
    gaslift::GasLiftState gasLift;
    fluidtracking::FluidTrackingState fluidTracking;
    trendoutput::TrendState trends;
    transient::TransientSolveState solve;

    thermal::ThermalDependencies thermalDependencies() const { return {sources, closure}; }
    transient::TransientDependencies dependencies(const thermal::ThermalDependencies &thermalModels,
                                                 transient::HydrateEnvelopeSolver hydrates) const {
        return {thermal, thermalModels, gasLift, fluidTracking, trends, hydrates};
    }
};

SProd::SProd(string nomeArquivoEntrada, string nomeArquivoLog, tipoValidacaoJson_t validacaoJson,
             tipoSimulacao_t tipoSimulacao, SimulationContext *Vvg1dSP, int TD, int vbloq,
             int reverso, double *compfonte, int *posicfonte, int nfontes,
             int redeperm)
    : arq(nomeArquivoEntrada, nomeArquivoLog, validacaoJson, tipoSimulacao, reverso, Vvg1dSP, redeperm),
      vg1dSP(Vvg1dSP) {
    if (TD >= 0)
        arq.tabelaDinamica = TD;
    assemble({.bloq = vbloq, .previousReverseLiquidFraction = 0.}, compfonte, posicfonte,
             nfontes);
}

SProd::SProd() = default;

SProd::SProd(Ler &parsedInput, const CarriedState &carried) : vg1dSP(parsedInput.vg1dSP) {
    arq.copiaSemJson(parsedInput);
    assemble(carried);
}

void SProd::loadSection(const SProd &other) {
    if (celula != nullptr)
        throw std::logic_error("SProd::loadSection: this system was already assembled");
    arq = other.arq;
    vg1dSP = other.vg1dSP;
    networkCoupling.takeParallelRole(other.networkCoupling);
    assemble(other.carriedState());
}

SProd::CarriedState SProd::carriedState() const {
    return {.noextremo = noextremo,
            .noinicial = noinicial,
            .derivaAnel = derivaAnel,
            .bloq = bloq,
            .previousReverseLiquidFraction = networkCoupling.betaRevini,
            .titRevini = networkCoupling.titRevini,
            .dtCicMin = transient.dtCicMin};
}

void SProd::setLogBranch() const {
    if ((*vg1dSP).chaverede == 1)
        logger.setTramo(arq.impfile, (*vg1dSP).qualRede);
}

void SProd::renova(int explicitScheme) {
    const auto transientStep = transientStateOf();
    transient::updateCells(transientStep, explicitScheme);
}

void SProd::renovaBuffer() {
    const auto transientStep = transientStateOf();
    transient::updateBufferFromSolution(transientStep);
}

void SProd::renovaBufferCego() {
    const auto transientStep = transientStateOf();
    transient::updateBufferFromCells(transientStep);
}

void SProd::renovaTemp() {
    const auto state = thermalStateOf();
    const auto sources = sourceStateOf();
    const auto closure = closureStateOf();
    const thermal::ThermalDependencies dependencies{sources, closure};
    thermal::updateDistributedMassTransfer(state, dependencies);
}

void SProd::renovaterm(int inflowMode, int vexpl) {
    const auto state = thermalStateOf();
    const auto sources = sourceStateOf();
    const auto closure = closureStateOf();
    const thermal::ThermalDependencies dependencies{sources, closure};
    thermal::updateFlowPartitionTerms(state, dependencies, inflowMode, vexpl);
}

void SProd::renovatermAfluFim() {
    const auto state = thermalStateOf();
    const auto sources = sourceStateOf();
    const auto closure = closureStateOf();
    const thermal::ThermalDependencies dependencies{sources, closure};
    thermal::updateOutletFlowPartitionTerms(state, dependencies);
}

void SProd::renovatermColIni() {
    const auto state = thermalStateOf();
    const auto sources = sourceStateOf();
    const auto closure = closureStateOf();
    const thermal::ThermalDependencies dependencies{sources, closure};
    thermal::updateInletFlowPartitionTerms(state, dependencies);
}

void SProd::calcCCpres(double titRev, double alfRev, double reverseLiquidFraction) {
    const auto transientStep = transientStateOf();
    transient::applyOutletPressureCondition(transientStep, titRev, alfRev,
                                            reverseLiquidFraction);
}

void SProd::calcCCBuffer(double titRev, double alfRev, double betRev) {
    const auto transientStep = transientStateOf();
    transient::applyOutletBufferCondition(transientStep, titRev, alfRev,
                                          betRev);
}

void SProd::determinaDT(int vexpli) {
    const auto transientStep = transientStateOf();
    transient::computeTimeStep(transientStep, vexpli);
}

void SProd::atenuaDtMax() {
    const auto transientStep = transientStateOf();
    transient::dampMaximumTimeStep(transientStep);
}

void SProd::avaliaVariaDpDt(int explicitScheme) {
    const auto transientStep = transientStateOf();
    transient::evaluatePressureRateOfChange(transientStep, explicitScheme);
}

void SProd::captureValveAreaRatios(sisprod::ValveSnapshotPhase phase) {
    const auto transientStep = transientStateOf();
    double *destination = phase == ValveSnapshotPhase::BeforeBoundaryUpdate
                              ? transientStep.valveAreaRatiosBeforeUpdate
                              : transientStep.valveAreaRatiosAfterUpdate;
    transient::captureValveAreaRatios(transientStep, destination);
}

void SProd::restringeDTporValv() {
    const auto transientStep = transientStateOf();
    transient::restrictTimeStepByValve(transientStep);
}

void SProd::solveLinGas() {
    const auto gasLift = gasLiftStateOf();
    const auto thermal = thermalStateOf();
    gaslift::solveGasLine(gasLift, thermal);
}

void SProd::EvoluiFrac(double alfrev, double betrev, int ciclo) {
    const auto transientStep = transientStateOf();
    transient::evolveFractions(transientStep, alfrev, betrev, ciclo);
}

void SProd::ReiniEvolFrac0() {
    const auto transientStep = transientStateOf();
    transient::restartFractionEvolutionInitial(transientStep);
}

void SProd::ReiniEvolFrac() {
    const auto state = transientStateOf();
    const auto gasLift = gasLiftStateOf();
    const auto thermal = thermalStateOf();
    transient::restartFractionEvolution(state, gasLift, thermal);
}

void SProd::AtualizaPig() {
    const auto transientStep = transientStateOf();
    transient::updatePig(transientStep);
}

void SProd::SolveAcopPV(int explicitScheme, int cycle) {
    setLogBranch();
    const auto transientStep = transientStateOf();
    transient::solvePressureVolumeCoupling(transientStep, explicitScheme, cycle);
}

void SProd::marchaEnergTrans(int ciclo, int ciclomax) {
    const auto state = thermalStateOf();
    const auto step = transientStateOf();
    thermal::advanceTransientEnergy(state, step, ciclo, ciclomax);
}

void SProd::atualizaMiniTab() {
    const auto transientStep = transientStateOf();
    transient::refreshFluidMiniTable(transientStep);
}

void SProd::atualizaCC1() {
    const auto transientStep = transientStateOf();
    transient::refreshInletCondition(transientStep);
}

void SProd::SolveTrans(double titRev, double alfRev, double reverseLiquidFraction, int nrede,
                       const ProFlu *collectorFluid) {
    setLogBranch();
    const auto models = transientCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies, transient::HydrateEnvelopeSolver{*this});
    transient::solveTransientStep(models.solve, dependencies, titRev, alfRev, reverseLiquidFraction,
                                  nrede, collectorFluid);
}

void SProd::ImprimeTrendP(int i, int nrede) {
    const auto trends = trendStateOf();
    trendoutput::writeProductionTrendRows(trends, i, nrede);
}

void SProd::ImprimeTrendPCab(int i, int nrede) {
    const auto trends = trendStateOf();
    trendoutput::writeProductionTrendHeader(trends, i, nrede);
}

void SProd::ImprimeTrendG(int i, int nrede) {
    const auto trends = trendStateOf();
    trendoutput::writeGasLineTrendRows(trends, i, nrede);
}

void SProd::ImprimeTrendGCab(int i, int nrede) {
    const auto trends = trendStateOf();
    trendoutput::writeGasLineTrendHeader(trends, i, nrede);
}

double SProd::marchaProdPerm1(double pchute) {
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::marchProductionSteady(models.search.march, dependencies, pchute);
}

double SProd::buscaProdPfundoPerm(double chute, int kontaTenta) {
    setLogBranch();
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchProductionBottomHolePressure(models.search, dependencies, chute, kontaTenta);
}

double SProd::buscaProdPfundoPermRev(double guess) {
    setLogBranch();
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchReverseProductionBottomHolePressure(models.search, dependencies, guess);
}

double SProd::buscaProdPfundoPerm2(double chute, int kontaTenta) {
    setLogBranch();
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchProductionBottomHolePressureSecondary(models.search, dependencies, chute, kontaTenta);
}

double SProd::buscaProdPfundoPerm3(double inletPressure) {
    setLogBranch();
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchProductionBottomHolePressureTertiary(models.search, dependencies, inletPressure);
}

double SProd::marchaProdPresPres1(double mchute) {
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::marchProductionPressureToPressure(models.search.march, dependencies, mchute);
}

double SProd::buscaProdPresPresPerm(double chute, double maxvaz, int kontaiter) {
    setLogBranch();
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchProductionPressureToPressure(models.search, dependencies, chute, maxvaz,
                                                      kontaiter);
}

double SProd::buscaProdPresPresPermRev(double chute, double maxvaz, int kontaiter) {
    setLogBranch();
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchReverseProductionPressureToPressure(models.search, dependencies, chute, maxvaz,
                                                             kontaiter);
}

double SProd::buscaProdPresPresPerm2(double massFlowRateGuess, double maximumFlowRate) {
    setLogBranch();
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchProductionPressureToPressureSecondary(models.search, dependencies, massFlowRateGuess, maximumFlowRate);
}

double SProd::buscaProdPresPresPerm3(double chute, double maxvaz) {
    setLogBranch();
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchProductionPressureToPressureTertiary(models.search, dependencies, chute, maxvaz);
}

double SProd::buscaInjPfundoPerm1(double guess) {
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchInjectionBottomHolePressure1(models.search, dependencies, guess);
}

double SProd::buscaInjPfundoPerm2(double guess) {
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchInjectionBottomHolePressure2(models.search, dependencies, guess);
}

double SProd::buscaInjPfundoPerm3(double guess) {
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchInjectionBottomHolePressure3(models.search, dependencies, guess);
}

double SProd::buscaInjPfundoPerm4() {
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchInjectionBottomHolePressure4(models.search, dependencies);
}

double SProd::buscaInjPfundoPerm5(double guess) {
    const auto models = steadyCallStateOf();
    const auto thermalDependencies = models.thermalDependencies();
    const auto dependencies = models.dependencies(thermalDependencies);
    return steady::searchInjectionBottomHolePressure5(models.search, dependencies, guess);
}

double SProd::hidroreverso(double hol, double vaz, double vazG) {
    const auto steady = steadyStateOf();
    return steady::reverseHydrostatic(steady, hol, vaz, vazG);
}

double SProd::hidroreversoInj(double hol, double vaz) {
    const auto steady = steadyStateOf();
    return steady::reverseInjectionHydrostatic(steady, hol, vaz);
}

double SProd::hidroTramoSecundario(double tit) {
    const auto steady = steadyStateOf();
    return steady::secondaryBranchHydrostatic(steady, tit);
}

double SProd::surfaceChokeOutletTemperature() {
    return thermal::surfaceChokeOutletTemperature(thermalStateOf());
}

void SProd::calcTempFim() {
    const auto thermal = thermalStateOf();
    thermal::computeOutletTemperature(thermal);
}

void SProd::assemble(const CarriedState &carried, double *compfonte, int *posicfonte,
                     int nfontes) {
    tables = PropertyTables();
    steadySearch = SteadySearch();
    allocateSolutionBuffers();
    applyCarriedState(carried);
    montasistema(compfonte, posicfonte, nfontes);
}

void SProd::allocateSolutionBuffers() {
    flut = FullMtx<double>(arq.ncelp, arq.nvarprofp + kProductionProfileFixedColumns);
    flutG = FullMtx<double>(arq.ncelg, arq.nvarprofg + kGasLineProfileFixedColumns);
    transient.systemMatrix =
        BandMtx<double>(kProductionUnknownsPerCell * arq.ncelp, kProductionLeftBandwidth, kProductionRightBandwidth);
    transient.rightHandSide = Vcr<double>(kProductionUnknownsPerCell * arq.ncelp);
    gasLift.systemMatrix = BandMtx<double>(kGasLineUnknownsPerCell * arq.ncelg, kGasLineBandwidth, kGasLineBandwidth);
    gasLift.rightHandSide = Vcr<double>(kGasLineUnknownsPerCell * arq.ncelg);
}

void SProd::applyCarriedState(const CarriedState &carried) {
    noextremo = carried.noextremo;
    noinicial = carried.noinicial;
    derivaAnel = carried.derivaAnel;
    bloq = carried.bloq;
    networkCoupling.betaRevini = carried.previousReverseLiquidFraction;
    networkCoupling.titRevini = carried.titRevini;
    transient.dtCicMin = carried.dtCicMin;
}

void SProd::HidroDescargaG() {
    const auto gasLift = gasLiftStateOf();
    gaslift::computeGasUnloadingHydrostatics(gasLift);
}

void SProd::HidroDescargaP() {
    const auto gasLift = gasLiftStateOf();
    gaslift::computeProductionUnloadingHydrostatics(gasLift);
}

bool SProd::hydrateEnvelopeDue() const {
    return arq.calculaEnvelope == 1 && vg1dSP->lixo5 <= arq.tfinal;
}

void SProd::solveHydrateEnvelopes() {
    if (!hydrateEnvelopeDue())
        return;
    FA_Hidrato(*this).solverHidrato();
    if (arq.lingas > 0)
        FA_Hidrato_Servico(*this).solverHidratoG();
}

namespace {
// Some views bind a `const T *const &` field to a `T *` member. C++20 binds such
// a reference to the member itself; a temporary there would leave the view
// with a copy that dangles.
constexpr bool bindsToTheMember() {
    int *member = nullptr;
    const int *const &field = member;
    return &field == &member;
}
static_assert(bindsToTheMember());

}  // namespace

sisprod::gaslift::GasLiftState SProd::gasLiftStateOf() {
    return sisprod::gaslift::GasLiftState{
        .celulaG = gasLift.celulaG,
        .celula = celula,
        .arq = arq,
        .vg1dSP = vg1dSP,
        .ncelGas = gasLift.ncelGas,
        .ncel = ncel,
        .chokeVGL = gasLift.chokeVGL,
        .chokeInj = gasLift.chokeInj,
        .posicVGLG = gasLift.posicVGLG,
        .posicVGLP = gasLift.posicVGLP,
        .gasSystemMatrix = gasLift.systemMatrix,
        .gasRightHandSide = gasLift.rightHandSide,
        .ColunaAnulaIni = gasLift.ColunaAnulaIni,
        .ColunaAnulaFim = gasLift.ColunaAnulaFim,
        .AnulaColunaIni = gasLift.AnulaColunaIni,
        .AnulaColunaFim = gasLift.AnulaColunaFim,
        .annulusThermalCoupling = gasLift.annulusThermalCoupling,
        .thermalSourceDisabled = thermalSourceDisabled,
        .presiniG = gasLift.presiniG,
        .tempiniG = gasLift.tempiniG,
        .pGSup = gasLift.pGSup,
        .dt = dt,
        .celInter = gasLift.celInter,
        .velInter = gasLift.velInter,
        .dtInter = gasLift.dtInter,
        .celInterIni = gasLift.celInterIni,
        .velInterIni = gasLift.velInterIni,
        .dtInterIni = gasLift.dtInterIni,
        .vazmedDesc = gasLift.vazmedDesc,
        .tempmedDEsc = gasLift.tempmedDEsc,
        .vazmaxMedDesc = gasLift.vazmaxMedDesc,
        .dtDesc = gasLift.dtDesc,
        .tempMedContDesc = gasLift.tempMedContDesc,
        .unloadingSampleCapacity = gasLift.unloadingSampleCapacity,
    };
}

sisprod::steady::SteadyStateState SProd::steadyStateOf() {
    return sisprod::steady::SteadyStateState{
        .celula = celula,
        .celulaG = gasLift.celulaG,
        .arq = arq,
        .vg1dSP = vg1dSP,
        .ncel = ncel,
        .ncelGas = gasLift.ncelGas,
        .chokeInj = gasLift.chokeInj,
        .chokeSup = chokeSup,
        .posicVGLG = gasLift.posicVGLG,
        .posicVGLP = gasLift.posicVGLP,
        .iterperm = iterperm,
        .searchOrigin = steadySearch.initialEstimateSearch,
        .monitConvPerm = steadySearch.monitConvPerm,
        .monitConvPermBase = steadySearch.monitConvPermBase,
        .derivaAnel = derivaAnel,
        .networkCoupled = gasLift.annulusThermalCoupling,
        .noextremo = noextremo,
        .thermalSourceDisabled = thermalSourceDisabled,
        .trocaTermicaLenta = steadySearch.trocaTermicaLenta,
        .pGSup = gasLift.pGSup,
        .presiniG = gasLift.presiniG,
        .tempiniG = gasLift.tempiniG,
        .presfim = presfim,
        .dt = dt,
        .tempRev = steadySearch.tempRev,
        .titE = titE,
        .nfluP = steadySearch.nfluP,
    };
}

sisprod::steady::SteadyStateSearchState SProd::searchStateOf() {
    return sisprod::steady::SteadyStateSearchState{
        .march = steadyStateOf(),
        .chuteHol = steadySearch.chuteHol,
        .fluiRevRede = steadySearch.fluiRevRede,
        .reverseSteady = steadySearch.steadyReverseFlow,
    };
}

sisprod::transient::TransientStepState SProd::transientStateOf() {
    return sisprod::transient::TransientStepState{
        .DTMaxMed = transient.DTMaxMed,
        .DpMaxMed = transient.DpMaxMed,
        .EstadoMaster1 = transient.EstadoMaster1,
        .aberto = transient.aberto,
        .abertoini = transient.abertoini,
        .alteraTempo = transient.alteraTempo,
        .betaE = betaE,
        .celInter = gasLift.celInter,
        .contaMaster1 = transient.contaMaster1,
        .cpg = tables.cpg,
        .dt = dt,
        .dtCFLMed = transient.dtCFLMed,
        .dtCFLTotal = transient.dtCFLTotal,
        .dtInter = gasLift.dtInter,
        .dtSimMed = transient.dtSimMed,
        .dtSimTotal = transient.dtSimTotal,
        .fontemassCRBuf = transient.fontemassCRBuf,
        .fontemassGRBuf = transient.fontemassGRBuf,
        .fontemassPRBuf = transient.fontemassPRBuf,
        .indevento = transient.indevento,
        .kontaGolfada = transient.kontaGolfada,
        .kontarestriDt = transient.kontarestriDt,
        .masChkSup = masChkSup,
        .modeloCompleto = transient.modeloCompleto,
        .momentoDesesp = transient.momentoDesesp,
        .chokeModeChanged = transient.chokeModeChanged,
        .mult = transient.mult,
        .presfim = presfim,
        .reinicia = transient.reinicia,
        .timeStepRestricted = transient.timeStepRestricted,
        .tempoaberto = transient.tempoaberto,
        .titVerifica = transient.titVerifica,
        .productionSolution = transient.rightHandSide,
        .titE = titE,
        .valveAreaRatiosBeforeUpdate = transient.valveAreaRatiosBeforeUpdate.data(),
        .valveAreaRatiosAfterUpdate = transient.valveAreaRatiosAfterUpdate.data(),
        .masterCriticalRatio = transient.masterValveCriticalRatios.data(),
        .velInter = gasLift.velInter,
        .indpigP = transient.indpigP,
        .indpigPini = transient.indpigPini,
        .abreM1 = transient.abreM1,
        .arq = arq,
        .celInterIni = gasLift.celInterIni,
        .celula = celula,
        .celulaG = gasLift.celulaG,
        .chokeSup = chokeSup,
        .dtCFL = transient.dtCFL,
        .dtInterIni = gasLift.dtInterIni,
        .dtSim = transient.dtSim,
        .dtauxCFL = transient.dtauxCFL,
        .dtauxFinal = transient.dtauxFinal,
        .fechaM1 = transient.fechaM1,
        .flut = flut,
        .flutG = flutG,
        .indTramo = indTramo,
        .jMedMov = transient.jMedMov,
        .kSP = transient.kSP,
        .productionMatrix = transient.systemMatrix,
        .menorDx = transient.menorDx,
        .masterOpenCount = static_cast<int>(transient.abreM1.size()),
        .ncel = ncel,
        .ncelGas = gasLift.ncelGas,
        .ncelperftransp = trends.ncelperftransp,
        .masterCloseCount = static_cast<int>(transient.fechaM1.size()),
        .noextremo = noextremo,
        .pGSup = gasLift.pGSup,
        .presE = presE,
        .presMedMov = transient.presMedMov,
        .tMedMov = transient.tMedMov,
        .taxaDTMax = transient.taxaDTMax,
        .taxaDpMax = transient.taxaDpMax,
        .tempE = tempE,
        .titRev = networkCoupling.titRev,
        .velInterIni = gasLift.velInterIni,
        .receb = transient.receb,
        .scheduledPigCount = static_cast<int>(transient.receb.size()),
        .vg1dSP = vg1dSP,
    };
}

sisprod::fluidtracking::FluidTrackingState SProd::fluidTrackingStateOf() {
    return sisprod::fluidtracking::FluidTrackingState{
        .celula = celula,
        .ncel = ncel,
        .arq = arq,
        .vg1dSP = vg1dSP,
        .noextremo = noextremo,
        .presE = presE,
        .tempE = tempE,
        .betaE = betaE,
        .trackRGO = transient.trackRGO,
        .trackDeng = transient.trackDeng,
        .kontaRenovaComp = transient.kontaRenovaComp,
        .iterperm = iterperm,
    };
}

sisprod::transient::TransientSolveState SProd::transientSolveStateOf() {
    return sisprod::transient::TransientSolveState{
        .step = transientStateOf(),
        .temperatura = temperatura,
        .derivaAnel = derivaAnel,
        .closingSubtitles = saidaSubTextoSis,
        .closingTitles = saidaTextoSis,
        .kontaRenovaComp = transient.kontaRenovaComp,
        .jVet = transient.jVet,
        .ncelperftransg = trends.ncelperftransg,
        .kontaTempoTransProfG = trends.kontaTempoTransProfG,
        .gasCrossSectionTrendBufferedCounts = trends.gasWallTrendBufferedCounts,
        .gasCrossSectionTrendCounts = trends.gasWallTrendCounts,
        .MatTrendTransG = trends.MatTrendTransG,
        .resettrendtransg = trends.resettrendtransg,
        .kontaTempoProfG = trends.kontaTempoProfG,
        .ntrendgB = trends.ntrendgB,
        .ntrendg = trends.ntrendg,
        .MatTrendG = trends.MatTrendG,
        .resettrendg = trends.resettrendg,
        .presiniG = gasLift.presiniG,
        .pGSupIni = transient.pGSupIni,
        .tempiniG = gasLift.tempiniG,
        .tempoabertoini = transient.tempoabertoini,
        .chokeInj = gasLift.chokeInj,
        .tmpLog = tmpLog,
        .contaLog = transient.contaLog,
        .TransMassModel = transient.TransMassModel,
        .dtCicMin = transient.dtCicMin,
        .ktMedMov = transient.ktMedMov,
        .alfMedMov = transient.alfMedMov,
        .networkCoupled = gasLift.annulusThermalCoupling,
        .poisson3D = coupling3D.poisson3D,
        .presVet = transient.presVet,
        .KontaImprime = transient.KontaImprime,
        .printPassCount = trends.trendOutputCount,
        .kontaTempoTransProf = trends.kontaTempoTransProf,
        .productionCrossSectionTrendBufferedCounts = trends.productionWallTrendBufferedCounts,
        .productionCrossSectionTrendCounts = trends.productionWallTrendCounts,
        .MatTrendTransP = trends.MatTrendTransP,
        .resettrendtrans = trends.resettrendtrans,
        .kontaTempoProf = trends.kontaTempoProf,
        .ntrendB = trends.ntrendB,
        .ntrend = trends.ntrend,
        .MatTrendP = trends.MatTrendP,
        .resettrend = trends.resettrend,
        .noinicial = noinicial,
        .tVet = transient.tVet,
        .jTotal = transient.jTotal,
        .pTotal = transient.pTotal,
        .alfTotal = transient.alfTotal,
        .trackDeng = transient.trackDeng,
        .trackRGO = transient.trackRGO,
        .kontaTempoCelUni = trends.kontaTempoCelUni,
        .alfVet = transient.alfVet,
    };
}

driftflux::coefficient::ClosureState SProd::closureStateOf() {
    return driftflux::coefficient::ClosureState{
        .celula = celula,
        .ncel = ncel,
        .vg1dSP = vg1dSP,
        .arq = arq,
        .selectors = {arq.CorreDisper, arq.CorreAnular, arq.CorreEstrat},
        .tGSup = tGSup,
        .alfE = alfE,
        .betaE = betaE,
        .presE = presE,
        .tempE = tempE,
        .iterperm = iterperm,
    };
}

sisprod::sources::SourceState SProd::sourceStateOf() {
    return sisprod::sources::SourceState{
        .celula = celula,
        .arq = arq,
        .vg1dSP = vg1dSP,
        .ncel = ncel,
        .modoPerm = modoPerm,
        .redeParalelaS = networkCoupling.redeParalelaS,
        .redeParalelaCCsecundario = networkCoupling.redeParalelaCCsecundario,
        .indFonteRedeParalelaIni = networkCoupling.indFonteRedeParalelaIni,
        .parallelSourceProductionLiquid = networkCoupling.parallelSourceProductionLiquid,
        .parallelSourceComplementaryLiquid = networkCoupling.parallelSourceComplementaryLiquid,
        .fonteMgRedeParalelaIni = networkCoupling.fonteMgRedeParalelaIni,
    };
}

sisprod::thermal::ThermalState SProd::thermalStateOf() {
    return sisprod::thermal::ThermalState{
        .celula = celula,
        .celulaG = gasLift.celulaG,
        .arq = arq,
        .latentHeatTable = tables.latentHeatTable.rowPointers,
        .vg1dSP = vg1dSP,
        .thermalSourceDisabled = thermalSourceDisabled,
        .productionNetworkCoupled = networkCoupling.secondaryThermalCoupling,
        .SecPrimIniRedeP = networkCoupling.SecPrimIniRedeP,
        .SecPrimFimRedeP = networkCoupling.SecPrimFimRedeP,
        .acertaIndAcop = coupling3D.acertaIndAcop,
        .poisson3D = coupling3D.poisson3D,
        .axisymmetricSolver = axisymmetricThermalSolver,
        .ncel = ncel,
        .chokeSup = chokeSup,
        .masChkSup = masChkSup,
        .noextremo = noextremo,
        .tGSup = tGSup,
        .CalcLat = CalcLat,
        .modeloCompleto = transient.modeloCompleto,
        .TransMassModel = transient.TransMassModel,
        .presE = presE,
        .tempE = tempE,
        .titE = titE,
        .alfE = alfE,
        .betaE = betaE,
        .aberto = transient.aberto,
        .temperatura = temperatura,
        .dt = dt,
        .dtCicMin = transient.dtCicMin,
        .indCelPoisson2D = transient.indCelPoisson2D,
        .poisson2DCellCount = static_cast<int>(transient.indCelPoisson2D.size()),
        .iterperm = iterperm,
        .trocaTermicaLenta = steadySearch.trocaTermicaLenta,
        .ColunaAnulaIni = gasLift.ColunaAnulaIni,
        .ColunaAnulaFim = gasLift.ColunaAnulaFim,
        .AnulaColunaIni = gasLift.AnulaColunaIni,
        .productionNetworkHeatCoupled = networkCoupling.primaryThermalCoupling,
        .PrimSecFimRedeP = networkCoupling.PrimSecFimRedeP,
        .PrimSecIniRedeP = networkCoupling.PrimSecIniRedeP,
        .ncelGas = gasLift.ncelGas,
        .chokeVGL = gasLift.chokeVGL,
        .pGSup = gasLift.pGSup,
        .presfim = presfim,
        .tempSup = networkCoupling.tempSup,
        .networkCoupled = gasLift.annulusThermalCoupling,
        .AnulaColunaFim = gasLift.AnulaColunaFim,
    };
}

trendoutput::TrendState SProd::trendStateOf() const {
    return trendoutput::TrendState{
        .arq = arq,
        .versao = versao,
        .vg1dSP = vg1dSP,
        .indTramo = indTramo,
        .printPassCount = trends.trendOutputCount,
        .production = {trends.MatTrendP, trends.ntrend,
                       trends.ntrendB},
        .gasLine = {trends.MatTrendG, trends.ntrendg, trends.ntrendgB},
        .productionCrossSection = {trends.MatTrendTransP, trends.productionWallTrendCounts,
                                   trends.productionWallTrendBufferedCounts},
        .gasLineCrossSection = {trends.MatTrendTransG, trends.productionWallTrendCounts,
                                trends.productionWallTrendBufferedCounts}};
}

SProd::SteadyCallState SProd::steadyCallStateOf() {
    return {closureStateOf(), sourceStateOf(), thermalStateOf(), gasLiftStateOf(), searchStateOf()};
}

SProd::TransientCallState SProd::transientCallStateOf() {
    return {closureStateOf(), sourceStateOf(), thermalStateOf(), gasLiftStateOf(), fluidTrackingStateOf(),
            trendStateOf(), transientSolveStateOf()};
}

void transient::HydrateEnvelopeSolver::operator()() const {
    system_.solveHydrateEnvelopes();
}
