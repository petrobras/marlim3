#ifndef SISPRODFLUIDTRACKING_H_
#define SISPRODFLUIDTRACKING_H_

// The state holds references; its builders include the referenced definitions.
class Cel;
class Ler;
class ProFlu;
struct SimulationContext;
class SProd;

namespace sisprod::fluidtracking {

/// State shared by black-oil property tracking and phase molar-fraction transport.
///
/// Each transport reads its time step from cells[1]; lastCell is the outlet index.
///
/// Scalars are held by reference so each transport reads them only when its
/// selected fluid model and tracking options require them.
struct FluidTrackingState {
    Cel *&celula;                          // celula
    int &ncel;                        // ncel
    Ler &arq;                           // arq
    SimulationContext *&vg1dSP;                  // simulationContext
    int &noextremo;                         // noextremo
    double &presE;                // presE
    double &tempE;             // tempE
    double &betaE;   // betaE
    int &trackRGO;                // trackRGO
    int &trackDeng;                 // trackDeng
    int &kontaRenovaComp;     // kontaRenovaComp

    /// Iteration indicator used to choose the density-correction reference cell.
    const int &iterperm;
};

/// Updates cell and accessory gas-density corrections. The iteration indicator
/// selects cell i or i - 1 only when density correction is enabled.
void correctGasSpecificGravity(Cel *const &celula, const Ler &input,
                               const int &iterperm, int i);

/// Transports gas-oil ratio, gas specific gravity, CO2 fraction, API gravity,
/// water content and density, and dead-oil viscosities as enabled by the fluid
/// model and tracking options. fluiRev is the fluid entering through the outlet
/// under reverse flow, taken by value.
void transportBlackOilProperties(const FluidTrackingState &state, ProFlu fluiRev);

/// Advances mixture molar fractions using upwind mixture compositions and
/// liquid mass rates adjusted for water and complementary fluid. Transports
/// water content and density and dead-oil viscosities under their model gates.
/// Refreshes enabled flash properties. fluiRev is the outlet reverse-flow
/// fluid, taken by value.
void transportPhaseMolarFractions(const FluidTrackingState &state, ProFlu fluiRev);

}  // namespace sisprod::fluidtracking

#endif  // SISPRODFLUIDTRACKING_H_
