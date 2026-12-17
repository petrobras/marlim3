#ifndef SISPRODTRANSIENT_H_
#define SISPRODTRANSIENT_H_

// Non-owning state views use forward-declared model types.
class Cel;
class CelG;
class Ler;
class choke;
class ChokeGas;
class ProFlu;
class solverP3D;
struct SimulationContext;
class SProd;
template <class T> class Vcr;
template <class T> class FullMtx;
template <class T> class BandMtx;


#include <chrono>
#include <string>
#include <vector>

namespace sisprod::thermal { struct ThermalState; struct ThermalDependencies; }
namespace sisprod::gaslift { struct GasLiftState; }

namespace sisprod::fluidtracking { struct FluidTrackingState; }
namespace trendoutput { struct TrendState; }

namespace sisprod {

namespace transient {

/// Invokes the hydrate-envelope solvers of the owning production system.
class HydrateEnvelopeSolver {
  public:
    explicit HydrateEnvelopeSolver(SProd &system) : system_(system) {}
    /// Runs the production and service-line solvers at the current step position.
    void operator()() const;

  private:
    SProd &system_;
};

/// Views of the physical models and trend writer used by transient orchestration.
struct TransientDependencies {
    const thermal::ThermalState &thermal;
    const thermal::ThermalDependencies &thermalDependencies;
    const gaslift::GasLiftState &gasLift;
    const fluidtracking::FluidTrackingState &fluidTracking;
    const trendoutput::TrendState &trends;
    HydrateEnvelopeSolver hydrates;
};

/// Live non-owning bindings used by transient cell and time-step operations.
/// Scalar and pointer references observe updates made by collaborating modules;
/// array pointers address storage owned by the production system.
struct TransientStepState {
    /// SProd::transient.DTMaxMed -- written.
    double &DTMaxMed;

    /// SProd::transient.DpMaxMed -- written.
    double &DpMaxMed;

    /// SProd::transient.EstadoMaster1 -- written.
    int &EstadoMaster1;

    /// SProd::transient.aberto -- written.
    int &aberto;

    /// SProd::transient.abertoini -- written.
    int &abertoini;

    /// SProd::transient.alteraTempo -- written.
    int &alteraTempo;

    /// SProd::betaE -- written.
    double &betaE;

    /// SProd::gasLift.celInter -- written.
    int &celInter;

    /// SProd::transient.contaMaster1 -- written.
    int &contaMaster1;

    /// SProd::tables.cpg -- bound storage, not accessed by this implementation.
    double **const &cpg;

    /// SProd::dt -- written.
    double &dt;

    /// SProd::transient.dtCFLMed -- written.
    double &dtCFLMed;

    /// SProd::transient.dtCFLTotal -- written.
    double &dtCFLTotal;

    /// SProd::gasLift.dtInter -- written.
    double &dtInter;

    /// SProd::transient.dtSimMed -- written.
    double &dtSimMed;

    /// SProd::transient.dtSimTotal -- written.
    double &dtSimTotal;

    /// SProd::transient.fontemassCRBuf -- written.
    double &fontemassCRBuf;

    /// SProd::transient.fontemassGRBuf -- written.
    double &fontemassGRBuf;

    /// SProd::transient.fontemassPRBuf -- written.
    double &fontemassPRBuf;

    /// SProd::transient.indevento -- written.
    int &indevento;

    /// SProd::transient.kontaGolfada -- written.
    int &kontaGolfada;

    /// SProd::transient.kontarestriDt -- written.
    int &kontarestriDt;

    /// SProd::masChkSup -- written.
    int &masChkSup;

    /// SProd::transient.modeloCompleto -- written.
    int &modeloCompleto;

    /// SProd::transient.momentoDesesp -- written.
    double &momentoDesesp;

    /// SProd::transient.chokeModeChanged -- written.
    bool &chokeModeChanged;

    /// SProd::transient.mult -- written.
    double &mult;

    /// SProd::presfim -- written.
    double &presfim;

    /// SProd::transient.reinicia -- written.
    int &reinicia;

    /// SProd::transient.timeStepRestricted -- written.
    bool &timeStepRestricted;

    /// SProd::transient.tempoaberto -- written.
    int &tempoaberto;

    /// SProd::transient.titVerifica -- written.
    double &titVerifica;

    /// SProd::transient.rightHandSide -- written.
    Vcr<double> &productionSolution;

    /// SProd::titE -- written.
    double &titE;

    /// SProd::transient.valveAreaRatiosBeforeUpdate -- written.
    double *valveAreaRatiosBeforeUpdate;

    /// SProd::transient.valveAreaRatiosAfterUpdate -- written.
    double *valveAreaRatiosAfterUpdate;

    /// SProd::transient.masterValveCriticalRatios -- written.
    double *masterCriticalRatio;

    /// SProd::gasLift.velInter -- written.
    double &velInter;

    /// SProd::transient.indpigP -- written.
    int &indpigP;

    /// SProd::transient.indpigPini -- written.
    int &indpigPini;

    /// SProd::transient.abreM1 -- read only.
    std::vector<double> &abreM1;

    /// SProd::arq -- mutable access.
    Ler &arq;

    /// SProd::gasLift.celInterIni -- read only.
    const int &celInterIni;

    /// SProd::celula -- fixed pointer binding with mutable cell access.
    Cel *const &celula;

    /// SProd::gasLift.celulaG -- fixed pointer binding with mutable cell access.
    CelG *const &celulaG;

    /// SProd::chokeSup -- mutable access.
    choke &chokeSup;

    /// SProd::transient.dtCFL -- mutable access.
    std::vector<double> &dtCFL;

    /// SProd::gasLift.dtInterIni -- read only.
    const double &dtInterIni;

    /// SProd::transient.dtSim -- mutable access.
    std::vector<double> &dtSim;

    /// SProd::transient.dtauxCFL -- mutable access.
    double &dtauxCFL;

    /// SProd::transient.dtauxFinal -- mutable access.
    double &dtauxFinal;

    /// SProd::transient.fechaM1 -- read only.
    std::vector<double> &fechaM1;

    /// SProd::flut -- read only.
    FullMtx<double> &flut;

    /// SProd::flutG -- read only.
    FullMtx<double> &flutG;

    /// SProd::indTramo -- read only.
    const int &indTramo;

    /// SProd::transient.jMedMov -- mutable access.
    double &jMedMov;

    /// SProd::transient.kSP -- mutable access.
    int &kSP;

    /// SProd::transient.systemMatrix -- mutable access.
    BandMtx<double> &productionMatrix;

    /// SProd::transient.menorDx -- read only.
    const double &menorDx;

    /// The number of scheduled Master1 opening events, SProd::transient.abreM1.size().
    int masterOpenCount;

    /// SProd::ncel -- read only.
    const int &ncel;

    /// SProd::gasLift.ncelGas -- read only.
    const int &ncelGas;

    /// SProd::trends.ncelperftransp -- read only.
    std::vector<int> &ncelperftransp;

    /// The number of scheduled Master1 closing events, SProd::transient.fechaM1.size().
    int masterCloseCount;

    /// SProd::noextremo -- read only.
    const int &noextremo;

    /// SProd::gasLift.pGSup -- mutable access.
    double &pGSup;

    /// SProd::presE -- mutable access.
    double &presE;

    /// SProd::transient.presMedMov -- mutable access.
    double &presMedMov;

    /// SProd::transient.tMedMov -- read only.
    const double &tMedMov;

    /// SProd::transient.taxaDTMax -- mutable access.
    std::vector<double> &taxaDTMax;

    /// SProd::transient.taxaDpMax -- mutable access.
    std::vector<double> &taxaDpMax;

    /// SProd::tempE -- mutable access.
    double &tempE;

    /// SProd::networkCoupling.titRev -- read only.
    const double &titRev;

    /// SProd::gasLift.velInterIni -- read only.
    const double &velInterIni;

    /// SProd::transient.receb -- read only.
    std::vector<int> &receb;

    /// The number of pigs, each with its receiver cell: SProd::transient.receb.size().
    int scheduledPigCount;

    /// SProd::vg1dSP -- fixed pointer binding with mutable global-state access.
    SimulationContext *const &vg1dSP;

};

/// Updates cells in increasing index order, using the first, interior, and outlet rules.
void updateCells(const TransientStepState &state, int expli = 0);

/// Updates an interior cell and its adjacent faces; i is an interior index.
void updateInteriorCell(const TransientStepState &state, int i, int expli);

/// Updates inlet state, snapshots, and flow properties; i is the inlet index zero.
void updateFirstCell(const TransientStepState &state, int i, int expli);

/// Updates outlet state, pressure correction, and flows; i equals ncel.
void updateLastCell(const TransientStepState &state, int i, int expli);

/// Refreshes phase flow rates and adjacent faces without taking full cell snapshots.
void updateFlowRates(const TransientStepState &state);

/// Copies solver values into the inlet, first interior, and outlet buffers,
/// including the outlet right face; mass-source buffers are unchanged.
void updateBufferFromSolution(const TransientStepState &state);

/// Copies cell values into the inlet, first interior, and outlet buffers,
/// then stores outlet mass sources; the outlet right-face buffers are unchanged.
void updateBufferFromCells(const TransientStepState &state);

/// Tests whether the throat area is strictly above one thousandth of the pipe area.
[[nodiscard]] bool surfaceChokeIsOpen(const TransientStepState &state);

/// Tests whether the throat area is strictly below one thousandth of the pipe area;

/// equality satisfies neither this predicate nor surfaceChokeIsOpen.
[[nodiscard]] bool surfaceChokeIsShut(const TransientStepState &state);

/// Applies the current-state outlet condition and choke-temperature correction.
/// titRev and alfRev are accepted but unused; betRev supplies the reverse liquid fraction.
void applyOutletPressureCondition(const TransientStepState &state, double titRev, double alfRev, double betRev);

/// Applies the buffered outlet condition with the supplied reverse-flow mixture.
void applyOutletBufferCondition(const TransientStepState &state, double titRev, double alfRev, double betRev);

/// Chooses and propagates the explicit or implicit time step after initial output
/// and porous-flow restrictions; its exact value determines the temporal mesh.
void computeTimeStep(const TransientStepState &state, int vexpli = 0);

/// Limits the time step by the cell wave speeds and propagates cell increments.
void computeExplicitTimeStep(const TransientStepState &state);

/// Applies ordered choke, transport, event, and valve controls to the time step.
void computeImplicitTimeStep(const TransientStepState &state, int explicitScheme = 0);

/// Updates the accepted/CFL histories and their fixed-denominator restriction rule.
void dampMaximumTimeStep(const TransientStepState &state);

/// Assesses block pressure and temperature rates, their histories, and model selection.
void evaluatePressureRateOfChange(const TransientStepState &state, int vexpli);

/// Restricts the inlet-cell increment during valve closing and records artificial gas additions.
void restrictTimeStepByValve(const TransientStepState &state);

/// Captures the current master and accessory valve area ratios in destination,
/// which must provide at least arq.nvalv + 1 entries.
void captureValveAreaRatios(const TransientStepState &state, double *destination);

/// Advances interior void and complementary-liquid fractions in parallel, applying
/// each outlet condition after its interior sweep completes, then advances pig fractions.
/// Collects cell restart flags serially after all fraction updates complete.
/// betrev and ciclo are accepted but unused; alfrev supplies the reverse void fraction.
void evolveFractions(const TransientStepState &state, double alfrev = 1., double betrev = 0., int ciclo = 0);

/// Reduces the current global time step using each cell's general, void fraction,
/// complementary liquid and pig movement limits, in that order.
/// Includes the outlet cell and keeps the step unless a limit is strictly smaller.
void restartFractionEvolutionInitial(const TransientStepState &state);

/// Restores void and pig void fractions where cell pressure exceeds -10.
void restartFractionEvolutionSub(const TransientStepState &state);

/// Propagates the reduced increment, advances the restored gas sub-step,
/// and restores void, complementary-liquid, and pig fractions in order.
void restartFractionEvolution(const TransientStepState &state, const gaslift::GasLiftState &gasLiftDependencies, const thermal::ThermalState &thermalDependencies);

/// Snapshots pig movement state, transfers pigs between cells, and prepares face liquid fractions.
void updatePig(const TransientStepState &state);

/// Builds each cell's pressure-volume equations in parallel, writing its two exclusive
/// matrix rows and right-hand-side entries, then solves the band system serially.
/// All cell assemblies complete before the solve. Configuration, fluid tables and
/// shared input data must remain stable throughout assembly; concurrent calls must
/// use distinct cell arrays, matrices and right-hand-side storage.
void solvePressureVolumeCoupling(const TransientStepState &state, int vexpli = 0, int ciclo = 0);

/// Generates fluid mini-tables and initializes the interior-cell mole inventories.
void refreshFluidMiniTable(const TransientStepState &state);

/// Updates active pressure-boundary quality and, for the gas-dominated model, the
/// complementary fraction. Unhandled model combinations retain their current values.
void refreshInletCondition(const TransientStepState &state);

/// Recentres cell and accessory mini-tables and evaluates enabled tables in parallel.
void generateFluidMiniTables(const TransientStepState &state);

/// Evaluates four ordered composition corners and supplies properties for nearly absent phases.
void fillFluidMiniTable(const TransientStepState &state, ProFlu &flui);

/// Copies the three outlet-face mass sources to their previous-time-level fields in every cell.
void storePreviousSources(const TransientStepState &state);

/// Evaluates cell wax deposition and updates outlet wall and heat-transfer properties.
void evaluateWaxDeposition(const TransientStepState &state);

/// Stores previous fractions and pig state, computes pig velocities, and receives pigs.
void storePreviousFractionsAndMovePigs(const TransientStepState &state);

/// Caches cell and upwind-face densities and cell viscosities before serial face propagation.
void cacheCellAndFaceDensities(const TransientStepState &state);

/// Live step bindings and the additional histories and output buffers
/// required to orchestrate one transient solve. References retain their owner storage.
struct TransientSolveState {
    /// State shared with cell, fraction, and time-step operations.
    TransientStepState step;

    /// SProd::temperatura -- written or read by the solve; not promised const.
    double &temperatura;

    /// SProd::derivaAnel -- written or read by the solve; not promised const.
    int &derivaAnel;

    /// SProd::saidaSubTextoSis -- read only.
    const char *const *closingSubtitles;

    /// SProd::saidaTextoSis -- read only.
    const char *const *closingTitles;

    /// SProd::transient.kontaRenovaComp -- written or read by the solve; not promised const.
    int &kontaRenovaComp;

    /// SProd::transient.jVet -- written or read by the solve; not promised const.
    std::vector<double> &jVet;

    /// SProd::trends.ncelperftransg -- written or read by the solve; not promised const.
    std::vector<int> &ncelperftransg;

    /// SProd::trends.kontaTempoTransProfG -- written or read by the solve; not promised const.
    int &kontaTempoTransProfG;

    /// SProd::trends.gasWallTrendBufferedCounts -- written or read by the solve; not promised const.
    int* &gasCrossSectionTrendBufferedCounts;

    /// SProd::trends.gasWallTrendCounts -- written or read by the solve; not promised const.
    int* &gasCrossSectionTrendCounts;

    /// SProd::trends.MatTrendTransG -- written or read by the solve; not promised const.
    double*** &MatTrendTransG;

    /// SProd::trends.resettrendtransg -- written or read by the solve; not promised const.
    double* &resettrendtransg;

    /// SProd::trends.kontaTempoProfG -- written or read by the solve; not promised const.
    int &kontaTempoProfG;

    /// SProd::trends.ntrendgB -- written or read by the solve; not promised const.
    int* &ntrendgB;

    /// SProd::trends.ntrendg -- written or read by the solve; not promised const.
    int* &ntrendg;

    /// SProd::trends.MatTrendG -- written or read by the solve; not promised const.
    double*** &MatTrendG;

    /// SProd::trends.resettrendg -- written or read by the solve; not promised const.
    double* &resettrendg;

    /// SProd::gasLift.presiniG -- written or read by the solve; not promised const.
    double &presiniG;

    /// SProd::transient.pGSupIni -- written or read by the solve; not promised const.
    double &pGSupIni;

    /// SProd::gasLift.tempiniG -- written or read by the solve; not promised const.
    double &tempiniG;

    /// SProd::transient.tempoabertoini -- written or read by the solve; not promised const.
    int &tempoabertoini;

    /// SProd::gasLift.chokeInj -- written or read by the solve; not promised const.
    ChokeGas &chokeInj;

    /// SProd::tmpLog -- written or read by the solve; not promised const.
    std::string &tmpLog;

    /// SProd::transient.contaLog -- written or read by the solve; not promised const.
    int &contaLog;

    /// SProd::transient.TransMassModel -- written or read by the solve; not promised const.
    int &TransMassModel;

    /// SProd::transient.dtCicMin -- written or read by the solve; not promised const.
    double &dtCicMin;

    /// SProd::transient.ktMedMov -- written or read by the solve; not promised const.
    double &ktMedMov;

    /// SProd::transient.alfMedMov -- written or read by the solve; not promised const.
    double &alfMedMov;

    /// SProd::gasLift.annulusThermalCoupling -- written or read by the solve; not promised const.
    bool &networkCoupled;

    /// SProd::coupling3D.poisson3D -- written or read by the solve; not promised const.
    solverP3D &poisson3D;

    /// SProd::transient.presVet -- written or read by the solve; not promised const.
    std::vector<double> &presVet;

    /// SProd::transient.KontaImprime -- written or read by the solve; not promised const.
    int &KontaImprime;

    /// SProd::trends.trendOutputCount -- written or read by the solve; not promised const.
    int &printPassCount;

    /// SProd::trends.kontaTempoTransProf -- written or read by the solve; not promised const.
    int &kontaTempoTransProf;

    /// SProd::trends.productionWallTrendBufferedCounts -- written or read by the solve; not promised const.
    int* &productionCrossSectionTrendBufferedCounts;

    /// SProd::trends.productionWallTrendCounts -- written or read by the solve; not promised const.
    int* &productionCrossSectionTrendCounts;

    /// SProd::trends.MatTrendTransP -- written or read by the solve; not promised const.
    double*** &MatTrendTransP;

    /// SProd::trends.resettrendtrans -- written or read by the solve; not promised const.
    double* &resettrendtrans;

    /// SProd::trends.kontaTempoProf -- written or read by the solve; not promised const.
    int &kontaTempoProf;

    /// SProd::trends.ntrendB -- written or read by the solve; not promised const.
    int* &ntrendB;

    /// SProd::trends.ntrend -- written or read by the solve; not promised const.
    int* &ntrend;

    /// SProd::trends.MatTrendP -- written or read by the solve; not promised const.
    double*** &MatTrendP;

    /// SProd::trends.resettrend -- written or read by the solve; not promised const.
    double* &resettrend;

    /// SProd::noinicial -- written or read by the solve; not promised const.
    int &noinicial;

    /// SProd::transient.tVet -- written or read by the solve; not promised const.
    std::vector<double> &tVet;

    /// SProd::transient.jTotal -- written or read by the solve; not promised const.
    double &jTotal;

    /// SProd::transient.pTotal -- written or read by the solve; not promised const.
    double &pTotal;

    /// SProd::transient.alfTotal -- written or read by the solve; not promised const.
    double &alfTotal;

    /// SProd::transient.trackDeng -- written or read by the solve; not promised const.
    int &trackDeng;

    /// SProd::transient.trackRGO -- written or read by the solve; not promised const.
    int &trackRGO;

    /// SProd::trends.kontaTempoCelUni -- written or read by the solve; not promised const.
    std::vector<int> &kontaTempoCelUni;

    /// SProd::transient.alfVet -- written or read by the solve; not promised const.
    std::vector<double> &alfVet;

};

/// Advances and reports one transient step, preserving the ordered coupling,
/// property, history, and output phases. Standalone lines advance their physics
/// here; network callers supply an advanced state for the common finalization.
/// Trend flushing is selected before synchronizing the network clock. Only
/// standalone lines advance lixo5 at the end of this call.
void solveTransientStep(const TransientSolveState &state, const TransientDependencies &dependencies,
                        double titRev, double alfRev, double reverseLiquidFraction,
                        int nrede, const ProFlu *reverseFluid);

}  // namespace transient
}  // namespace sisprod

#endif  // SISPRODTRANSIENT_H_
