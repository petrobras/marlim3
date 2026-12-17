#define _USE_MATH_DEFINES // Enables M_PI, which estrat.h uses, on MinGW.
#include "DriftFluxClosure.h"

// <math.h> is load-bearing: the Colebrook loop below calls abs() on double
// operands, and picking up int abs(int) instead would truncate the iterate and
// the convergence delta, ending the loop early with badly wrong values. The
// static_assert fails the build if the overload ever stops being the
// floating-point one.
#include <math.h>
#include <numbers>

#include <type_traits>

// Needed only by driftflux::coefficient below: the correlations part above
// reads nothing but its arguments. estrat.h and mapa.h bring the two
// flow-pattern map classes the variants construct on the stack.
#include "Leitura.h"
#include "SisProdConstants.h"
#include "celula3.h"
#include "estrat.h"
#include "mapa.h"
#include "SimulationContext.h"

static_assert(std::is_same<decltype(abs(1.5)), double>::value,
              "abs() must resolve to the double overload; see the Colebrook "
              "loop in bhagwatGhajarCore");

namespace driftflux {
namespace correlations {
namespace {

/// Sign carried by the duct inclination, negative for downward flow.
///
/// Choi, Hibiki Ishii and Franca Lahey all derive it the same way. It is a
/// plain comparison rather than copysign, which would return -1 for negative
/// zero where this returns 1.
inline double inclinationSignOf(double inclinationAngle) {
    return inclinationAngle < 0. ? -1. : 1.;
}

/// Cross sectional area of a circular duct.
inline double ductArea(double diameter) {
    return std::numbers::pi * diameter * diameter / 4.;
}

/// Forces the drift velocity to point along the inclination when the flow is
/// nearly stagnant.
///
/// Below a combined superficial velocity of 0.01 m/s the correlations can
/// return a drift velocity whose sign contradicts the duct inclination, which
/// is unphysical: buoyancy drives gas upward. All five correlations apply it.
///
/// @param ug1              Volumetric gas flow rate.
/// @param ul1              Volumetric liquid flow rate.
/// @param A1               Duct cross sectional area.
/// @param tet              Duct inclination in radians, negative downward.
/// @param ud               Drift velocity, corrected in place.
inline void alignDriftWithInclination(double ug1, double ul1, double A1,
                                      double tet, double &ud) {
    const double superficialVelocity = fabs(ug1 / A1) + fabs(ul1 / A1);
    if (superficialVelocity < 0.01 && tet > 0. && ud < 0.)
        ud = fabs(ud);
    else if (superficialVelocity < 0.01 && tet < 0. && ud > 0.)
        ud = -fabs(ud);
}

/// Darcy friction factor, Haaland estimate refined by Colebrook iteration.
///
/// @param eps               Roughness divided by diameter.
/// @param reynolds          Reynolds number, already floored away from zero.
/// @return Darcy friction factor.
///
/// The Colebrook iteration runs until successive estimates differ by less
/// than 1e-3, with no bound on its count. If the iterate turns into NaN the
/// convergence delta does too, and a NaN comparison is false, so the loop
/// exits.
double darcyFrictionFactor(double eps, double reynolds) {
    if (reynolds > 2400) { // turbulent flow regime
        double valHalland =
            (1 / (-18e-1 * log10(pow((eps / (3.7)), 1.11) + (69e-1 / (reynolds + 1e-15)))));
        valHalland *= valHalland; // Haaland.
        double fat;
        double dif;
        do {
            const double den =
                -2 * log10(((eps) / 3.7) + 2.51 / ((reynolds + 1e-15) * sqrt(abs(valHalland))));
            fat = 1 / (den * den); // Colebrook.
            dif = abs(fat - valHalland);
            valHalland = fat;
        } while (dif >= 1e-3);
        return fat;
    }
    return 64. / (reynolds); // 16.
}

/// Shared implementation of the two Bhagwat and Ghajar variants.
///
/// Bhagwat, S. M. and Ghajar, A. J. (2014), "A flow pattern independent drift
/// flux model based void fraction correlation for a wide range of gas liquid
/// two phase flow", International Journal of Multiphase Flow, vol. 59.
///
/// The published correlation builds the distribution parameter from three
/// additive terms and the drift velocity from an inclination factor, a
/// buoyancy scale and three correction factors. The two exported variants run
/// exactly this algorithm and differ only in which Reynolds number feeds the
/// friction factor and the Reynolds dependent terms.
///
/// @param reynolds Reynolds number the variant selects, mixture or liquid.
///
/// @note This variant carries no flow direction sign, unlike Choi, Hibiki Ishii
///       and Franca Lahey. Taking -1 for downward flow, as they do, is not a
///       fix: it drives the Froude radicand negative, and although the resulting
///       NaN never reaches c0 or ud, it makes both guards below permanently
///       false, so the duct shape term would stop being zeroed and
///       C4 would stop flipping for downward low Froude flow.
///       Direction is handled by C4, factor C4 of the published
///       model.
void bhagwatGhajarCore(double rhol, double rhog, double tensup, double alf,
                       double reynolds, double gasFlowRate, double ul1, double diameter,
                       double rug, double tet, double &c0, double &ud,
                       double correcHor) {
    const double A1 = ductArea(diameter);
    const double mixtureDensity = alf * rhog + (1. - alf) * rhol;


    const double Froude = sqrt(rhog / (rhol - rhog)) * ((gasFlowRate) / A1) / sqrt(9.81 * diameter * cos(tet));
    const double massQuality = (rhog * fabs(gasFlowRate) / A1) / ((rhog * fabs(gasFlowRate) / A1) + (rhol * fabs(ul1) / A1));
    const double noSlipGasFraction = (fabs(gasFlowRate) / A1) / ((fabs(gasFlowRate) / A1) + (fabs(ul1) / A1));

    const double eps = rug / diameter;

    if (reynolds < 0.0000001)
        reynolds = 0.0000001;
    const double fat = darcyFrictionFactor(eps, reynolds);

    double rgrl2 = rhog / rhol;
    rgrl2 *= rgrl2;
    double reymix2 = reynolds / 1000;
    reymix2 *= reymix2;
    const double termo1 = (2 - rgrl2) / (1 + reymix2);
    const double termo2 = (pow(((1 + rgrl2 * cos(tet)) / (1 + cos(tet))), (1 - alf) / 5.)) /
             (1 + 1 / reymix2);
    const double C1 = 0.2; // circular or annular duct; a rectangular one would be 0.4.
    double C01 = (C1 - C1 * sqrt(rhog / rhol)) * (pow((2.6 - noSlipGasFraction), 0.15) - sqrt(fat)) * pow((1 - massQuality), 1.5);
    if (gasFlowRate * ul1 < 0.)
        C01 = 0;
    if (tet >= -50 * std::numbers::pi / 180. && tet <= 0 && Froude <= 0.1)
        C01 = 0.0;
    c0 = termo1 + termo2 + C01; // Distribution parameter.

    const double viscl1 = diameter * (fabs(gasFlowRate / A1) + fabs(ul1 / A1)) * mixtureDensity / reynolds;
    const double termoud1 = (0.35 * sin(tet) + 0.45 * cos(tet));
    const double termoud2 = sqrt((9.81 * diameter * (rhol - rhog) / rhol)) * sqrt(1 - alf);
    const double C2 =
        (viscl1 / 0.001 > 10) ? pow((0.434 / (log10(viscl1 / 0.001))), 0.15) : 1.0;
    const double La = sqrt(tensup / (9.81 * (rhol - rhog))) / diameter;
    const double C3 =
        (La < 0.025) ? pow((La / 0.025), 0.90) : 1.0;
    const double C4 =
        (tet >= -(50 * std::numbers::pi / 180.) && tet < 0 && Froude <= 0.1) ? -1.0 : 1.0;
    ud = correcHor * termoud1 * termoud2 * C2 * C3 * C4; // Drift velocity.
    alignDriftWithInclination(gasFlowRate, ul1, A1, tet, ud);
}

} // namespace

void BhagwatGhajar(double rhol, double gasDensity, double tensup, double voidFraction,
                   double mixtureReynolds, double reymixL, double gasFlowRate, double ul1,
                   double diameter, double rug, double tet, double &c0, double &ud,
                   double correcHor) {
    bhagwatGhajarCore(rhol, gasDensity, tensup, voidFraction, mixtureReynolds,
                      gasFlowRate, ul1, diameter, rug, tet, c0, ud,
                      correcHor);
}

void BhagwatGhajarMod(double rhol, double gasDensity, double tensup, double voidFraction,
                      double reymix, double liquidReynolds, double gasFlowRate,
                      double ul1, double diameter, double rug, double tet,
                      double &c0, double &ud, double correcHor) {
    bhagwatGhajarCore(rhol, gasDensity, tensup, voidFraction, liquidReynolds,
                      gasFlowRate, ul1, diameter, rug, tet, c0, ud,
                      correcHor);
}

void Choi(double rhol, double rhog, double tensup, double alf,
          double reymix, double reymixL, double ug1, double ul1,
          double dia, double rug, double tet, double &c0, double &ud,
          double correcHor) {
    const double sinal = inclinationSignOf(tet);
    const double A1 = ductArea(dia);
    ud = correcHor * sinal * 0.0246 * cos(tet) + 1.606 * pow(sisprod::kGravity * tensup * (rhol - rhog) / (rhol * rhol), 0.25) * sin(tet);
    c0 = 2. / (1 + pow(reymix / 1000., 2.)) + (1.2 - 0.2 * sqrt(rhog / rhol) * (1 - exp(-18 * alf))) / (1 + pow(1000. / reymix, 2.));
    alignDriftWithInclination(ug1, ul1, A1, tet, ud);
}

void HibikiIshii(double rhol, double rhog, double tensup, double alf,
                 double reymix, double reymixL, double ug1, double ul1,
                 double dia, double rug, double tet, double &c0, double &ud,
                 double correcHor) {
    const double sinal = inclinationSignOf(tet);
    const double A1 = ductArea(dia);
    c0 = 1. + (1. - alf) / (alf + 4. * sqrt(rhog / rhol));
    ud = (correcHor * sinal * (1. - alf) / (alf + 4. * sqrt(rhog / rhol))) * sqrt(sisprod::kGravity * fabs(sin(tet)) * dia * (rhol - rhog) * (1. - alf) / (0.015 * rhol));
    alignDriftWithInclination(ug1, ul1, A1, tet, ud);
}

void FrancaLahey(double rhol, double rhog, double tensup, double alf,
                 double reymix, double reymixL, double ug1, double ul1,
                 double dia, double rug, double tet, double &c0, double &ud,
                 double correcHor) {
    const double sinal = inclinationSignOf(tet);
    c0 = 1.04;
    ud = correcHor * sinal * 0.466;
    const double A1 = ductArea(dia);
    alignDriftWithInclination(ug1, ul1, A1, tet, ud);
}

namespace {

/// Blends Bhagwat Ghajar and Choi across the inclination band from 5 to 20
/// degrees, which is selector 5 in all three regimes.
///
/// @warning Two properties here are load bearing. BhagwatGhajarMod runs before
///          Choi because both write c0 and ud, so the order decides which
///          result the temporaries hold. And the interpolation keeps the form
///          ratio*x + (1 - ratio)*xMod, because rearranging it to
///          xMod + ratio*(x - xMod) is algebraically identical and rounds
///          differently.
void blendAcrossInclination(double rhol, double rhog, double tensup,
                            double alf, double reymix, double reymixL,
                            double ug1, double ul1, double dia,
                            double rug, double tet, double &c0, double &ud,
                            double correcHor) {
    if (fabs(tet) < 5 * std::numbers::pi / 180.) {
        BhagwatGhajar(rhol, rhog, tensup, alf, reymix,
                      reymixL, ug1, ul1, dia, rug,
                      tet, c0, ud, correcHor);
    } else if (fabs(tet) > 20 * std::numbers::pi / 180.) {
        Choi(rhol, rhog, tensup, alf, reymix,
             reymixL, ug1, ul1, dia, rug, tet,
             c0, ud, correcHor);
    } else {
        const double raz = (fabs(tet) - 5 * std::numbers::pi / 180.) / (15 * std::numbers::pi / 180.);
        BhagwatGhajarMod(rhol, rhog, tensup, alf, reymix,
                         reymixL, ug1, ul1, dia, rug,
                         tet, c0, ud, correcHor);
        const double c0temp = c0;
        const double udtemp = ud;
        Choi(rhol, rhog, tensup, alf, reymix,
             reymixL, ug1, ul1, dia, rug, tet,
             c0, ud, correcHor);
        c0 = raz * c0 + (1. - raz) * c0temp;
        ud = raz * ud + (1. - raz) * udtemp;
    }
}

/// Applies the selectors that every flow regime accepts.
///
/// Anything outside this set falls through and leaves c0 and ud exactly as the
/// caller passed them. That fall-through is observable behaviour, which is also
/// why the three regimes keep separate case sets instead of sharing one table.
void applyCommonCorrelation(int correlationIndex, double rhol, double rhog,
                            double tensup, double alf, double reymix,
                            double reymixL, double ug1, double ul1,
                            double dia, double rug, double tet, double &c0,
                            double &ud, double correcHor) {
    switch (correlationIndex) {
    case 0:
        Choi(rhol, rhog, tensup, alf, reymix,
             reymixL, ug1, ul1, dia, rug, tet,
             c0, ud, correcHor);
        break;
    case 1:
        BhagwatGhajar(rhol, rhog, tensup, alf, reymix,
                      reymixL, ug1, ul1, dia, rug,
                      tet, c0, ud, correcHor);
        break;
    case 4:
        BhagwatGhajarMod(rhol, rhog, tensup, alf, reymix,
                         reymixL, ug1, ul1, dia, rug,
                         tet, c0, ud, correcHor);
        break;
    case 5:
        blendAcrossInclination(rhol, rhog, tensup, alf,
                               reymix, reymixL, ug1, ul1,
                               dia, rug, tet, c0, ud, correcHor);
        break;
    }
}

} // namespace

void C0UdDisperso(double rhol, double gasDensity, double tensup, double voidFraction,
                  double mixtureReynolds, double liquidReynolds, double gasFlowRate, double liquidFlowRate,
                  double diameter, double rug, double tet, double &c0, double &ud,
                  double correcHor, int estabCol, int correlationIndex) {
    applyCommonCorrelation(correlationIndex, rhol, gasDensity, tensup, voidFraction,
                           mixtureReynolds, liquidReynolds, gasFlowRate, liquidFlowRate, diameter,
                           rug, tet, c0, ud, correcHor);
}

void C0UdAnularChurn(double rhol, double gasDensity, double tensup, double voidFraction,
                     double mixtureReynolds, double liquidReynolds, double gasFlowRate,
                     double liquidFlowRate, double diameter, double rug, double tet,
                     double &c0, double &ud, double correcHor, int estabCol, int correlationIndex) {
    // Hibiki Ishii is accepted in this regime and in no other.
    if (correlationIndex == 3) {
        HibikiIshii(rhol, gasDensity, tensup, voidFraction, mixtureReynolds,
                    liquidReynolds, gasFlowRate, liquidFlowRate, diameter, rug,
                    tet, c0, ud, correcHor);
        return;
    }
    applyCommonCorrelation(correlationIndex, rhol, gasDensity, tensup, voidFraction,
                           mixtureReynolds, liquidReynolds, gasFlowRate, liquidFlowRate, diameter,
                           rug, tet, c0, ud, correcHor);
}

void C0UdEstratificado(double rhol, double gasDensity, double tensup, double voidFraction,
                       double mixtureReynolds, double liquidReynolds, double gasFlowRate,
                       double liquidFlowRate, double diameter, double rug, double tet,
                       double &c0, double &ud, double correcHor, int estabCol,
                       int correlationIndex) {
    // Franca Lahey is accepted in this regime and in no other.
    if (correlationIndex == 2) {
        FrancaLahey(rhol, gasDensity, tensup, voidFraction, mixtureReynolds,
                    liquidReynolds, gasFlowRate, liquidFlowRate, diameter, rug,
                    tet, c0, ud, correcHor);
        return;
    }
    applyCommonCorrelation(correlationIndex, rhol, gasDensity, tensup, voidFraction,
                           mixtureReynolds, liquidReynolds, gasFlowRate, liquidFlowRate, diameter,
                           rug, tet, c0, ud, correcHor);
}

}  // namespace correlations

namespace coefficient {

using enum sisprod::AccessoryKind;

/*
 * The five variants disagree about which cell's accessory the horizontal
 * correction reads, whether the flow-pattern map runs at all, whether the
 * transition counter is kept, and which of arq.escorregaTran and
 * arq.escorregaPerm ends the calculation, so each keeps its own control flow
 * and shares only the blocks they have exactly in common.
 *
 * The `// beta doubt` markers sit on the unconditional assignments of betI.
 */

namespace {

/*
 * Data sources.
 *
 * The five variants read three sources: CalcC0Ud and CalcC0UdIni read exactly
 * the same fields, and so do CalcC0UdBuf and CalcC0UdIniBuf -- the
 * initialisation variants differ from the others in control flow, not in
 * source. What varies is instantaneous versus buffered versus steady state.
 *
 * The hooks are called AT THE POINT OF USE, never hoisted into a local at the
 * top of a body: a value read once and reused would turn a conditional read
 * into an unconditional one. gasForSign and gasFlowRate are separate hooks
 * because they are separate expressions in the instantaneous variants: the
 * sign tests read QG, while the flow rate is MC - Mliqini.
 *
 * Stateless structs with static members, resolved at compile time, defined in
 * the same translation unit as their only callers: no indirect call survives.
 */

/// Instantaneous state -- instantaneous and initialization.
struct InstantaneousSource {
    /// Value whose SIGN the variant tests. Not the flow rate: these variants
    /// branch on QG but divide MC - Mliqini by the density.
    static double gasForSign(const Cel *cells, int index) { return cells[index].QG; }
    /// Gas mass flow: total minus its liquid part.
    static double gasFlowRate(const Cel *cells, int index) {
        return cells[index].MC - cells[index].Mliqini;
    }
    /// Liquid mass flow.
    static double liquidFlowRate(const Cel *cells, int index) { return cells[index].Mliqini; }
};

/// Buffered network state -- buffered and bufferedInitialization.
struct BufferedSource {
    /// Value whose SIGN the variant tests. Here it is the same expression as the
    /// flow rate, unlike the instantaneous source; both hooks are kept so the
    /// two roles stay distinguishable at the call sites.
    static double gasForSign(const Cel *cells, int index) {
        return cells[index].MCBuf - cells[index].MliqiniBuf;
    }
    /// Buffered gas mass flow: total minus its liquid part.
    static double gasFlowRate(const Cel *cells, int index) {
        return cells[index].MCBuf - cells[index].MliqiniBuf;
    }
    /// Buffered liquid mass flow.
    static double liquidFlowRate(const Cel *cells, int index) { return cells[index].MliqiniBuf; }
};

/// Steady state -- steadyState. It takes the magnitude of both rates and
/// never tests their sign, so it has no gasForSign.
struct SteadyStateSource {
    /// Gas mass flow, magnitude only -- the steady-state variant never branches
    /// on direction, which is why this source has no gasForSign.
    static double gasFlowRate(const Cel *cells, int index) {
        return fabs(cells[index].MC - cells[index].Mliqini);
    }
    /// Liquid mass flow, magnitude only.
    static double liquidFlowRate(const Cel *cells, int index) {
        return fabs(cells[index].Mliqini);
    }
};

/// Liquid holdup at the face, for the transient variants.
///
/// Shared by CalcC0Ud and CalcC0UdBuf: gasForSign supplies the gas rate the
/// sign tests read, QG or MCBuf - MliqiniBuf. It is called at each test rather
/// than read once into a local, so a value tested twice is read twice.
///
/// Of the two localtiny guards, the first replaces a holdup derived from a
/// vanishing gas rate, the second rejects one that has collapsed onto either
/// end of its range.
template <typename Source>
double transientLiquidHoldup(const ClosureState &state, int ind) {
    double hns;
    if (ind > 0)
        hns = 1. - state.celula[ind - 1].alfPigD;
    else
        hns = 1. - state.celula[ind].alf;
    if (Source::gasForSign(state.celula, ind) < 0)
        hns = 1. - state.celula[ind].alfPigE;
    if (fabs(Source::gasForSign(state.celula, ind)) < (*state.vg1dSP).localtiny * 1e-5) {
        if (fabs(state.celula[ind].alfPigE) < (*state.vg1dSP).localtiny && fabs(1. - state.celula[ind].alfPigE) < (*state.vg1dSP).localtiny && fabs(state.celula[ind - 1].alfPigD) > (*state.vg1dSP).localtiny && fabs(1. - state.celula[ind - 1].alfPigD) > (*state.vg1dSP).localtiny)
            hns = 1. - state.celula[ind - 1].alfPigD;
        else if (fabs(state.celula[ind - 1].alfPigD) < (*state.vg1dSP).localtiny && fabs(1. - state.celula[ind - 1].alfPigD) < (*state.vg1dSP).localtiny && fabs(state.celula[ind].alfPigE) > (*state.vg1dSP).localtiny && fabs(1. - state.celula[ind].alfPigE) > (*state.vg1dSP).localtiny)
            hns = 1. - state.celula[ind].alfPigE;
        else
            hns = 0.5 * (1. - state.celula[ind].alfPigE + 1. - state.celula[ind - 1].alfPigD);
    }
    if (hns < (*state.vg1dSP).localtiny || hns > 1. - (*state.vg1dSP).localtiny)
        hns = 0.5 * (1. - state.celula[ind].alfPigE + 1. - state.celula[ind - 1].alfPigD);
    return hns;
}

/// Duct inclination seen by the face, for the transient variants.
///
/// The length-weighted mean of the two duct inclinations, overridden two cells
/// downstream of a shut choke by whichever single duct the flow actually comes
/// from. Shared by CalcC0Ud and CalcC0UdBuf.
///
/// The weighting reads cellLength against dutoL and leftCellLength against
/// duto -- crossed, which is the usual interpolation. CalcC0UdPerm weights it
/// the other way round and therefore does not use this function.
template <typename Source>
double transientInclinationAngle(const ClosureState &state, int ind) {
    const double dtot = state.celula[ind].dxL + state.celula[ind].dx;
    const double cellLength = state.celula[ind].dx;
    const double leftCellLength = state.celula[ind].dxL;
    double ang = (cellLength * state.celula[ind].dutoL.teta + leftCellLength * state.celula[ind].duto.teta) / dtot;
    if (ind >= 2) {
        if (state.celula[ind - 2].acsr.tipo == kAccessoryChoke && state.celula[ind - 2].acsr.chk.AreaGarg <= (1e-3)) {
            if (Source::gasForSign(state.celula, ind) >= 0)
                ang = state.celula[ind].duto.teta;
            else
                ang = state.celula[ind].dutoR.teta;
        } else {
            if (Source::gasForSign(state.celula, ind) >= 0)
                ang = state.celula[ind].dutoL.teta;
            else
                ang = state.celula[ind].duto.teta;
        }
    }
    return ang;
}

/// Sign correction applied to the drift term on a horizontal face.
///
/// The four transient variants differ in which cell's accessory opens the
/// guard: CalcC0Ud reads the upstream one, the other three the face's own, so
/// the accessory cell is a parameter.
///
/// The two arms differ in more than the accessory: the first requires both
/// junction angles to agree in sign, the second reads the downstream angle
/// alone. So the guard is not decorative, and a call site that passed the wrong
/// cell would change results wherever the two cells carry different accessories.
double horizontalDriftSignOf(const ClosureState &state, int ind, int accessoryCellIndex) {
    double correcHor = 1.;
    if (fabs(state.celula[ind].duto.teta) < 1e-10) {
        if (state.celula[accessoryCellIndex].acsr.tipo != kAccessoryChoke || state.celula[accessoryCellIndex].acsr.chk.AreaGarg > 1e-10) {
            if (state.celula[ind].angEsq < 0 && state.celula[ind].angDir < 0)
                correcHor = -1.;
            else if (state.celula[ind].angEsq > 0 && state.celula[ind].angDir > 0)
                correcHor = 1.;
        } else {
            if (state.celula[ind].angDir < 0)
                correcHor = -1.;
            else if (state.celula[ind].angDir > 0)
                correcHor = 1.;
        }
    }
    return correcHor;
}

/// Liquid holdup at the face, for the initialisation variants.
///
/// Same shape as the transient one, reading the inlet void fraction instead of
/// the neighbouring cell's. Shared by CalcC0UdIni and CalcC0UdIniBuf.
///
/// One guard mixes the two: the second condition of the else-if tests
/// celula[ind - 1].alfPigD while everything around it reads the inlet
/// fraction.
template <typename Source>
double inletLiquidHoldup(const ClosureState &state, int ind) {
    double hns = 1 - state.alfE;
    if (Source::gasForSign(state.celula, ind) < 0)
        hns = 1. - state.celula[ind].alfPigE;
    if (fabs(Source::gasForSign(state.celula, ind)) < (*state.vg1dSP).localtiny * 1e-5) {
        if (fabs(state.celula[ind].alfPigE) < (*state.vg1dSP).localtiny && fabs(1. - state.celula[ind].alfPigE) < (*state.vg1dSP).localtiny && fabs(state.alfE) > (*state.vg1dSP).localtiny && fabs(1. - state.alfE) > (*state.vg1dSP).localtiny)
            hns = 1 - state.alfE;
        else if (fabs(state.alfE) < (*state.vg1dSP).localtiny && fabs(1. - state.celula[ind - 1].alfPigD) < (*state.vg1dSP).localtiny && fabs(state.celula[ind].alfPigE) > (*state.vg1dSP).localtiny && fabs(1. - state.celula[ind].alfPigE) > (*state.vg1dSP).localtiny)
            hns = 1. - state.celula[ind].alfPigE;
        else
            hns = 0.5 * (1. - state.celula[ind].alfPigE + 1. - state.alfE);
    }
    if (hns < (*state.vg1dSP).localtiny || hns > 1. - (*state.vg1dSP).localtiny)
        hns = 0.5 * (1. - state.celula[ind].alfPigE + 1. - state.alfE);
    return hns;
}

/// No slip while a pig occupies the face: the drift terms are forced off and the
/// flow pattern is pinned to slug.
///
/// The body of both arms of the pig guard in the two transient variants: the
/// conditions differ, what they do does not.
void applyPigOverride(const ClosureState &state, int ind, double &c0, double &ud) {
    c0 = 1.;
    ud = 0.;
    state.celula[ind].arranjo = 1.;
    state.celula[ind - 1].arranjoR = 1.;
    state.celula[ind - 1].perdaEstratL = 0.;
    state.celula[ind - 1].perdaEstratG = 0.;
}

/// The phase properties the flow scales are built from.
///
/// Named for the same reason as MixtureProperties: five adjacent doubles are
/// five chances to transpose a pair with nothing to catch it.
struct PhaseProperties {
    double rlm;
    double gasDensity;
    double viscl1;
    double gasViscosity;
    double liquidHoldup;
};

/// The scalars the closure helpers below read, named instead of counted.
///
/// Built once per variant with designated initializers, immediately before the
/// Reynolds guard that gates both helpers, so a transposed pair of doubles
/// shows on the line where it happens. The field order is the one the
/// correlation signatures use.
///
/// The fields are REFERENCES, for the reason ClosureState holds references:
/// several of these locals are assigned again further down, and a copy taken
/// here would freeze the value at construction rather than at use.
struct MixtureProperties {
    const double &rlm;
    const double &gasDensity;
    const double &tensup1;
    const double &voidFraction;
    const double &gasFlowRate;     ///< A volumetric rate.
    const double &liquidFlowRate;  ///< A volumetric rate.
    const double &diameter;
    const double &flowArea;
    const double &mixtureReynolds;
    const double &liquidReynolds;
    const double &ang;
    const double &correcHor;
};

/// Pressure and temperature the property model is evaluated at, for CalcC0Ud.
struct MeanConditions {
    double pressure;
    double temperature;
};

MeanConditions instantaneousMeanConditions(const ClosureState &state, int cellIndex) {
    const double meanPressure = cellIndex == state.ncel ? state.celula[cellIndex].pres : state.celula[cellIndex].presaux;
    const double meanTemperature = cellIndex < state.ncel ? state.celula[cellIndex].temp : state.tGSup;
    return MeanConditions{meanPressure, meanTemperature};
}

/// Phase properties at the face, from the instantaneous state.
///
/// The only variant that consults the cached densities rpCi, rcCi and rgCi: at
/// the two ends of the line it calls the property model, and in between it
/// takes the cache. The other four always call the model.
PhaseProperties instantaneousPhaseProperties(const ClosureState &state, int ind, double betI,
                                             double pmed, double tmed,
                                             double liquidHoldup, double &tensup1) {
    double rlm;
    double viscl1;
    if (state.celula[ind].QL < 0.) {
        if (ind == 0 || ind == state.ncel)
            rlm = (1 - betI) * state.celula[ind].flui.MasEspLiq(pmed, tmed) + betI * state.celula[ind].fluicol.MasEspFlu(pmed, tmed);
        else
            rlm = (1 - betI) * state.celula[ind].rpCi + betI * state.celula[ind].rcCi;
        viscl1 = (1 - betI) * state.celula[ind].flui.ViscOleo(pmed, tmed) + betI * state.celula[ind].fluicol.VisFlu(pmed, tmed);
        tensup1 = (1 - betI) * state.celula[ind].flui.TensSuper(pmed, tmed) + betI * state.celula[ind].fluicol.TensSuper(pmed, tmed);
    } else {
        if (ind == 0 || ind == state.ncel)
            rlm = (1 - betI) * state.celula[ind - 1].flui.MasEspLiq(pmed, tmed) + betI * state.celula[ind - 1].fluicol.MasEspFlu(pmed, tmed);
        else
            rlm = (1 - betI) * state.celula[ind].rpCi + betI * state.celula[ind - 1].rcCi;
        viscl1 = (1 - betI) * state.celula[ind - 1].flui.ViscOleo(pmed, tmed) + betI * state.celula[ind - 1].fluicol.VisFlu(pmed, tmed);
        tensup1 = (1 - betI) * state.celula[ind - 1].flui.TensSuper(pmed, tmed) + betI * state.celula[ind - 1].fluicol.TensSuper(pmed, tmed);
    }

    double rgm;
    double viscg1;
    if (state.celula[ind].QG < 0.) {
        if (ind == 0 || ind == state.ncel)
            rgm = state.celula[ind].flui.MasEspGas(pmed, tmed);
        else
            rgm = state.celula[ind].rgCi;
        viscg1 = state.celula[ind].flui.ViscGas(pmed, tmed);
    } else {
        if (ind == 0 || ind == state.ncel)
            rgm = state.celula[ind - 1].flui.MasEspGas(pmed, tmed);
        else
            rgm = state.celula[ind].rgCi;
        viscg1 = state.celula[ind - 1].flui.ViscGas(pmed, tmed);
    }
    return PhaseProperties{rlm, rgm, viscl1, viscg1, liquidHoldup};
}

/// The dispersed and stratified closures, evaluated as a pair and then
/// blended: one helper fills it, the other reads it.
struct FlowPatternPair {
    double dispersedC0;
    double dispersedUd;
    double stratifiedC0;
    double stratifiedUd;
};

/// The flow rates and the two Reynolds numbers built from them.
///
/// The five call sites take these apart with a structured binding, so THE ORDER
/// OF THESE FIELDS IS LOAD-BEARING: reordering them silently rebinds every call
/// site to the wrong values.
struct FlowScales {
    double gasVolumetricFlowRate;
    double liquidVolumetricFlowRate;
    double diameter;
    double area;
    double mixture;
    double liquid;
};

/// Flow rates, duct size and Reynolds numbers, the same in all five variants
/// apart from where the rates come from.
///
/// The duct diameter is chosen INSIDE this function, not passed in, because
/// celula[ind - 1].duto.a is read only when ind > 0 and the gas
/// volumetric flow rate is not negative. Taking it as an argument would make
/// that read unconditional.
template <typename Source>
FlowScales flowScalesOf(const ClosureState &state, int ind, const PhaseProperties &phases) {
    double ug1 = Source::gasFlowRate(state.celula, ind) / phases.gasDensity;
    double ul1 = Source::liquidFlowRate(state.celula, ind) / phases.rlm;
    double dia1 = state.celula[ind].duto.a;
    if (ind > 0 && ug1 >= 0)
        dia1 = state.celula[ind - 1].duto.a;
    double A1 = std::numbers::pi * dia1 * dia1 / 4.;

    double rmed = phases.liquidHoldup * phases.rlm + (1 - phases.liquidHoldup) * phases.gasDensity;
    double visc = (phases.liquidHoldup * phases.viscl1 + (1 - phases.liquidHoldup) * phases.gasViscosity) / pow(10., 3.);
    double mixtureReynolds = dia1 * rmed * (fabs(ug1) / A1 + fabs(ul1) / A1) / visc;
    double nreyl = dia1 * phases.rlm * (fabs(ug1) / A1 + fabs(ul1) / A1) / (phases.viscl1 / 1000.);
    return FlowScales{ug1, ul1, dia1, A1, mixtureReynolds, nreyl};
}

/// Dispersed and stratified closure, evaluated as a pair; the same in all five
/// variants.
void evaluateFlowPatternPair(const ClosureState &state, int i, const MixtureProperties &mix,
                             FlowPatternPair &pair) {
    driftflux::correlations::C0UdDisperso(mix.rlm, mix.gasDensity, mix.tensup1, mix.voidFraction, mix.mixtureReynolds, mix.liquidReynolds, mix.gasFlowRate, mix.liquidFlowRate, mix.diameter,
                                          state.celula[i].duto.rug, mix.ang, pair.dispersedC0, pair.dispersedUd, mix.correcHor,
                                          state.celula[i].estabCol, state.selectors.CorreDisper);
    driftflux::correlations::C0UdEstratificado(mix.rlm, mix.gasDensity, mix.tensup1, mix.voidFraction, mix.mixtureReynolds, mix.liquidReynolds, mix.gasFlowRate, mix.liquidFlowRate, mix.diameter,
                                               state.celula[i].duto.rug, mix.ang, pair.stratifiedC0, pair.stratifiedUd, mix.correcHor,
                                               state.celula[i].estabCol, state.selectors.stratified);
}

/// Blends the dispersed and stratified results by superficial velocity, with a
/// linear ramp between the two limits.
///
/// The ramp is written (1. - raz) * stratified + raz * dispersed
/// and MUST stay that way: the algebraically equal
/// dispersed + (1. - raz) * (stratified - dispersed) rounds differently.
void blendBySuperficialVelocity(const MixtureProperties &mix, const FlowPatternPair &pair,
                                double &c0, double &ud) {
    double jmax = 0.05;
    double jmin = 0.005;
    if ((fabs(mix.gasFlowRate) + fabs(mix.liquidFlowRate)) / mix.flowArea > jmax) {
        c0 = pair.stratifiedC0;
        ud = pair.stratifiedUd;
    } else if ((fabs(mix.gasFlowRate) + fabs(mix.liquidFlowRate)) / mix.flowArea < jmin) {
        c0 = pair.dispersedC0;
        ud = pair.dispersedUd;
    } else {
        double raz = (jmax - (fabs(mix.gasFlowRate) + fabs(mix.liquidFlowRate)) / mix.flowArea) / (jmax - jmin);
        c0 = ((1. - raz) * pair.stratifiedC0 + raz * pair.dispersedC0);
        ud = ((1. - raz) * pair.stratifiedUd + raz * pair.dispersedUd);
    }
}

/// Dispersed closure, upgraded to annular/churn when the pattern says so.
void evaluateDispersedOrAnnular(const ClosureState &state, int cellIndex, const MixtureProperties &mix,
                                int flowPattern, double &c0, double &ud) {
    driftflux::correlations::C0UdDisperso(mix.rlm, mix.gasDensity, mix.tensup1, mix.voidFraction, mix.mixtureReynolds, mix.liquidReynolds, mix.gasFlowRate, mix.liquidFlowRate, mix.diameter,
                                          state.celula[cellIndex].duto.rug, mix.ang, c0, ud, mix.correcHor,
                                          state.celula[cellIndex].estabCol, state.selectors.CorreDisper);
    if (flowPattern == -2) {
        driftflux::correlations::C0UdAnularChurn(mix.rlm, mix.gasDensity, mix.tensup1, mix.voidFraction, mix.mixtureReynolds, mix.liquidReynolds, mix.gasFlowRate, mix.liquidFlowRate,
                                                 mix.diameter, state.celula[cellIndex].duto.rug, mix.ang, c0, ud,
                                                 mix.correcHor, state.celula[cellIndex].estabCol,
                                                 state.selectors.CorreAnular);
    }
}

/// Discards the computed slip when the deck disables it: the field read is
/// escorregaTran in the four transient variants and escorregaPerm in the
/// steady-state one.
void applyNoSlipOverride(int slipEnabled, double &c0, double &ud) {
    if (slipEnabled == 0) {
        c0 = 1.;
        ud = 0.;
    }
}

}  // namespace

void instantaneous(const ClosureState &state, int ind, double &c0, double &ud) {
    state.celula[ind].transic0 = state.celula[ind].transic;
    c0 = 1.;
    ud = 0.;
    if (state.celula[ind - 1].velPig > 0 && state.celula[ind - 1].estadoPig == 1) {
        applyPigOverride(state, ind, c0, ud);
    } else if (state.celula[ind].velPig < 0 && state.celula[ind].estadoPig == 1) {
        applyPigOverride(state, ind, c0, ud);
    } else if ((state.celula[ind].acsr.tipo != kAccessoryPump || state.celula[ind].acsr.bcs.freqnova <= 1.)) {
        const double hol0 = transientLiquidHoldup<InstantaneousSource>(state, ind);
        const double voidFraction = 1 - hol0;

        double betI = state.celula[ind].betL;
        if (ind > 0)
            betI = state.celula[ind - 1].betPigD;
        if (((0. * state.celula[ind].QG + 1 * state.celula[ind].QL) < 0.))
            betI = state.celula[ind].betPigE;

        const MeanConditions conditions = instantaneousMeanConditions(state, ind);
        const double pmed = conditions.pressure;
        const double tmed = conditions.temperature;

        const double correcHor = horizontalDriftSignOf(state, ind, ind - 1);

        double tensup1;
        const PhaseProperties phases = instantaneousPhaseProperties(
            state, ind, betI, pmed, tmed, hol0, tensup1);
        const double rlm = phases.rlm;
        const double gasDensity = phases.gasDensity;
        const double viscl1 = phases.viscl1;
        const double gasViscosity = phases.gasViscosity;

        auto [gasFlowRate, liquidFlowRate, diameter, flowArea, mixtureReynolds, liquidReynolds] =
            flowScalesOf<InstantaneousSource>(state, ind,
                                {.rlm = rlm,
                                 .gasDensity = gasDensity,
                                 .viscl1 = viscl1,
                                 .gasViscosity = gasViscosity,
                                 .liquidHoldup = hol0});

        int xarr1 = 1;
        const double ang = transientInclinationAngle<InstantaneousSource>(state, ind);

        double atenua = 20;

        const MixtureProperties mix{
            .rlm = rlm,
            .gasDensity = gasDensity,
            .tensup1 = tensup1,
            .voidFraction = voidFraction,
            .gasFlowRate = gasFlowRate,
            .liquidFlowRate = liquidFlowRate,
            .diameter = diameter,
            .flowArea = flowArea,
            .mixtureReynolds = mixtureReynolds,
            .liquidReynolds = liquidReynolds,
            .ang = ang,
            .correcHor = correcHor,
        };
        if (mixtureReynolds > 1e-30) {
            if (fabs(0 * ang + 1 * state.celula[ind].duto.teta) < 45. * std::numbers::pi / 180. && hol0 < 0.99 && hol0 > 0.01 && ind < state.ncel - 1) {
                gasFlowRate = (state.celula[ind].MC - state.celula[ind].Mliqini) / gasDensity;
                liquidFlowRate = state.celula[ind].Mliqini / rlm;

                estratificado testamapa(diameter, liquidFlowRate, gasFlowRate, rlm, gasDensity, viscl1 / pow(10., 3.), gasViscosity / pow(10., 3.), hol0,
                                        state.celula[ind].duto.teta, state.celula[ind].duto.rug / diameter);

                if (state.selectors.stratified == 2)
                    testamapa.mapaTD();
                else
                    testamapa.mapaTD(1);

                xarr1 = testamapa.arr;

                if (xarr1 == -1) {
                    if (state.celula[ind].arranjo != 0) {
                        if (((state.celula[ind].arranjo != xarr1) || state.celula[ind].transic > 0)) {
                            if ((state.celula[ind].arranjo != xarr1) && state.celula[ind].transic > 0)
                                state.celula[ind].transic = 0;
                            state.celula[ind].transic++;
                            if (state.celula[ind].transic > atenua - 1)
                                state.celula[ind].transic = 0;
                        } else
                            state.celula[ind].transic = 0;
                    }
                    state.celula[ind].arranjo = xarr1 = testamapa.arr;
                    state.celula[ind - 1].arranjoR = testamapa.arr;
                    state.celula[ind - 1].perdaEstratL = testamapa.fatorperdaLiq;
                    state.celula[ind - 1].perdaEstratG = testamapa.fatorperdaGas;
                    FlowPatternPair pair;
                    evaluateFlowPatternPair(state, ind, mix, pair);

                    blendBySuperficialVelocity(mix, pair, c0, ud);

                    if (state.celula[ind].transic > 0) {
                        c0 = (c0 * state.celula[ind].transic + state.celula[ind].c0 * (atenua - state.celula[ind].transic)) / atenua;
                        ud = (ud * state.celula[ind].transic + state.celula[ind].ud * (atenua - state.celula[ind].transic)) / atenua;
                    }
                }
            }
            if (xarr1 == 1) {

                arranjo testamapa2(diameter, liquidFlowRate / flowArea, gasFlowRate / flowArea, rlm, gasDensity, viscl1 / pow(10., 3.), gasViscosity / pow(10., 3.), hol0,
                                   state.celula[ind].duto.teta, tensup1, state.arq.mapaArranjo, state.vg1dSP);
                xarr1 = testamapa2.verificaArr();

                evaluateDispersedOrAnnular(state, ind, mix, xarr1, c0, ud);
                if (fabs(gasFlowRate / state.celula[ind].duto.area) > 5. && voidFraction >= 0.75) {
                    atenua = 20;
                    if (state.selectors.CorreAnular == 3 && state.selectors.CorreDisper == 1)
                        atenua = 200;
                }

                if (state.celula[ind].arranjo != 0) {
                    if ((xarr1 != state.celula[ind].arranjo || state.celula[ind].transic > 0)) {
                        if (xarr1 != state.celula[ind].arranjo && state.celula[ind].transic > 0)
                            state.celula[ind].transic = 0;
                        state.celula[ind].transic++;
                        if (state.celula[ind].transic > atenua - 1)
                            state.celula[ind].transic = 0;
                    } else
                        state.celula[ind].transic = 0;
                }
                if (state.celula[ind].transic > 0) {
                    c0 = (c0 * state.celula[ind].transic + state.celula[ind].c0 * (atenua - state.celula[ind].transic)) / atenua;
                    ud = (ud * state.celula[ind].transic + state.celula[ind].ud * (atenua - state.celula[ind].transic)) / atenua;
                }
                state.celula[ind].arranjo = xarr1;
                state.celula[ind - 1].arranjoR = xarr1;
            }
            state.celula[ind].c0Spare = c0;
            state.celula[ind].udSpare = ud;
        }
    }
    applyNoSlipOverride(state.arq.escorregaTran, c0, ud);
}

void buffered(const ClosureState &state, int ind, double &c0, double &ud) {
    c0 = 1.;
    ud = 0.;
    if (state.celula[ind - 1].velPig > 0 && state.celula[ind - 1].estadoPig == 1) {
        applyPigOverride(state, ind, c0, ud);
    } else if (state.celula[ind].velPig < 0 && state.celula[ind].estadoPig == 1) {
        applyPigOverride(state, ind, c0, ud);
    } else if ((state.celula[ind].acsr.tipo != kAccessoryPump || state.celula[ind].acsr.bcs.freqnova <= 1.)) {
        const double razdx = state.celula[ind].dxL / (state.celula[ind].dx + state.celula[ind].dxL);
        const double liquidHoldup = transientLiquidHoldup<BufferedSource>(state, ind);
        const double voidFraction = 1 - liquidHoldup;

        const double betI = state.celula[ind].betPigE; // beta doubt

        double pmed;

        pmed = razdx * state.celula[ind].presBuf + (1 - razdx) * state.celula[ind].presLBuf;
        if (ind == state.ncel)
            pmed = state.celula[ind].presBuf;
        double tmed = state.celula[ind].tempL;
        if (state.celula[ind].VTemper < 0.) {
            if (ind < state.ncel)
                tmed = state.celula[ind].temp;
            else
                tmed = state.tGSup;
        }

        const double correcHor = horizontalDriftSignOf(state, ind, ind);

        double rlm;
        double viscl1;
        double tensup1;
        if ((state.celula[ind].MliqiniBuf) < 0.) {
            rlm = (1 - betI) * state.celula[ind].flui.MasEspLiq(pmed, tmed) + betI * state.celula[ind].fluicol.MasEspFlu(pmed, tmed);
            viscl1 = (1 - betI) * state.celula[ind].flui.ViscOleo(pmed, tmed) + betI * state.celula[ind].fluicol.VisFlu(pmed, tmed);
            tensup1 = (1 - betI) * state.celula[ind].flui.TensSuper(pmed, tmed) + betI * state.celula[ind].fluicol.TensSuper(pmed, tmed);
        } else {
            rlm = (1 - betI) * state.celula[ind - 1].flui.MasEspLiq(pmed, tmed) + betI * state.celula[ind - 1].fluicol.MasEspFlu(pmed, tmed);
            viscl1 = (1 - betI) * state.celula[ind - 1].flui.ViscOleo(pmed, tmed) + betI * state.celula[ind - 1].fluicol.VisFlu(pmed, tmed);
            tensup1 = (1 - betI) * state.celula[ind - 1].flui.TensSuper(pmed, tmed) + betI * state.celula[ind - 1].fluicol.TensSuper(pmed, tmed);
        }

        double rgm;
        double viscg1;
        if ((state.celula[ind].MCBuf - state.celula[ind].MliqiniBuf) < 0.) {
            rgm = state.celula[ind].flui.MasEspGas(pmed, tmed);
            viscg1 = state.celula[ind].flui.ViscGas(pmed, tmed);
        } else {
            rgm = state.celula[ind - 1].flui.MasEspGas(pmed, tmed);
            viscg1 = state.celula[ind - 1].flui.ViscGas(pmed, tmed);
        }

        auto [gasFlowRate, liquidFlowRate, diameter, flowArea, mixtureReynolds, liquidReynolds] =
            flowScalesOf<BufferedSource>(state, ind,
                                {.rlm = rlm,
                                 .gasDensity = rgm,
                                 .viscl1 = viscl1,
                                 .gasViscosity = viscg1,
                                 .liquidHoldup = liquidHoldup});

        int xarr1 = 1;
        const double inclinationAngle = transientInclinationAngle<BufferedSource>(state, ind);
        double atenua = 20;
        const MixtureProperties mix{
            .rlm = rlm,
            .gasDensity = rgm,
            .tensup1 = tensup1,
            .voidFraction = voidFraction,
            .gasFlowRate = gasFlowRate,
            .liquidFlowRate = liquidFlowRate,
            .diameter = diameter,
            .flowArea = flowArea,
            .mixtureReynolds = mixtureReynolds,
            .liquidReynolds = liquidReynolds,
            .ang = inclinationAngle,
            .correcHor = correcHor,
        };
        if (mixtureReynolds > 1e-30) {
            if (fabs(0 * inclinationAngle + 1 * state.celula[ind].duto.teta) < 45. * std::numbers::pi / 180. && liquidHoldup < 0.99 && liquidHoldup > 0.01 && ind < state.ncel - 1) {
                gasFlowRate = (state.celula[ind].MCBuf - state.celula[ind].MliqiniBuf) / rgm;
                liquidFlowRate = (state.celula[ind].MliqiniBuf) / rlm;

                xarr1 = state.celula[ind].arranjo;
                if (xarr1 == -1) {

                    FlowPatternPair pair;
                    evaluateFlowPatternPair(state, ind, mix, pair);

                    blendBySuperficialVelocity(mix, pair, c0, ud);

                    if (state.celula[ind].transic > 0) {
                        c0 = (c0 * state.celula[ind].transic + state.celula[ind].c0 * (atenua - state.celula[ind].transic)) / atenua;
                        ud = (ud * state.celula[ind].transic + state.celula[ind].ud * (atenua - state.celula[ind].transic)) / atenua;
                    }
                }
            }
            if (xarr1 != -1) {

                evaluateDispersedOrAnnular(state, ind, mix, xarr1, c0, ud);
                if (fabs(gasFlowRate / state.celula[ind].duto.area) > 5. && voidFraction >= 0.75) {
                    atenua = 20;
                    if (state.selectors.CorreAnular == 3 && state.selectors.CorreDisper == 1)
                        atenua = 200;
                }

                if (state.celula[ind].transic > 0) {
                    c0 = (c0 * state.celula[ind].transic + state.celula[ind].c0 * (atenua - state.celula[ind].transic)) / atenua;
                    ud = (ud * state.celula[ind].transic + state.celula[ind].ud * (atenua - state.celula[ind].transic)) / atenua;
                }
                state.celula[ind].arranjo = xarr1;
                state.celula[ind - 1].arranjoR = xarr1;
            }
            state.celula[ind].c0Spare = c0;
            state.celula[ind].udSpare = ud;
        }
    }
    applyNoSlipOverride(state.arq.escorregaTran, c0, ud);
}

void initialization(const ClosureState &state, int ind, double &c0, double &ud) {
    c0 = 1.;
    ud = 0.;
    if (state.celula[ind].velPig < 0 && state.celula[ind].estadoPig == 1) {
        c0 = 1.;
        ud = 0.;
        state.celula[ind].arranjo = 1.;

    } else if ((state.celula[ind].acsr.tipo != kAccessoryPump || state.celula[ind].acsr.bcs.freqnova <= 1.)) {
        const double hol0 = inletLiquidHoldup<InstantaneousSource>(state, ind);
        const double voidFraction = 1 - hol0;

        const double betI = state.celula[ind].betPigE; // beta doubt

        const double pmed = ind == state.ncel ? state.celula[ind].pres : state.presE;
        const double tmed = state.tempE;

        const double correcHor = horizontalDriftSignOf(state, ind, ind);

        double rlm;
        double viscl1;
        double tensup1;
        if (state.celula[ind].QL < 0.) {
            rlm = (1 - betI) * state.celula[ind].flui.MasEspLiq(pmed, tmed) + betI * state.celula[ind].fluicol.MasEspFlu(pmed, tmed);
            viscl1 = (1 - betI) * state.celula[ind].flui.ViscOleo(pmed, tmed) + betI * state.celula[ind].fluicol.VisFlu(pmed, tmed);
            tensup1 = (1 - betI) * state.celula[ind].flui.TensSuper(pmed, tmed) + betI * state.celula[ind].fluicol.TensSuper(pmed, tmed);
        } else {
            rlm = (1 - betI) * (*state.celula[ind].fluiL).MasEspLiq(pmed, tmed) + betI * state.celula[ind].fluicol.MasEspFlu(pmed, tmed);
            viscl1 = (1 - betI) * (*state.celula[ind].fluiL).ViscOleo(pmed, tmed) + betI * state.celula[ind].fluicol.VisFlu(pmed, tmed);
            tensup1 = (1 - betI) * (*state.celula[ind].fluiL).TensSuper(pmed, tmed) + betI * state.celula[ind].fluicol.TensSuper(pmed, tmed);
        }

        double rgm;
        double viscg1;
        if (state.celula[ind].QG < 0.) {
            rgm = state.celula[ind].flui.MasEspGas(pmed, tmed);
            viscg1 = state.celula[ind].flui.ViscGas(pmed, tmed);
        } else {
            rgm = (*state.celula[ind].fluiL).MasEspGas(pmed, tmed);
            viscg1 = (*state.celula[ind].fluiL).ViscGas(pmed, tmed);
        }

        auto [gasFlowRate, liquidFlowRate, diameter, flowArea, mixtureReynolds, liquidReynolds] =
            flowScalesOf<InstantaneousSource>(state, ind,
                                {.rlm = rlm,
                                 .gasDensity = rgm,
                                 .viscl1 = viscl1,
                                 .gasViscosity = viscg1,
                                 .liquidHoldup = hol0});

        int xarr1 = 1;
        double dtot = state.celula[ind].dxL + state.celula[ind].dx;
        double razL = state.celula[ind].dxL;
        double raz = state.celula[ind].dx;
        double ang = (raz * state.celula[ind].dutoL.teta + razL * state.celula[ind].duto.teta) / dtot;
        double atenua = 20.;
        const MixtureProperties mix{
            .rlm = rlm,
            .gasDensity = rgm,
            .tensup1 = tensup1,
            .voidFraction = voidFraction,
            .gasFlowRate = gasFlowRate,
            .liquidFlowRate = liquidFlowRate,
            .diameter = diameter,
            .flowArea = flowArea,
            .mixtureReynolds = mixtureReynolds,
            .liquidReynolds = liquidReynolds,
            .ang = ang,
            .correcHor = correcHor,
        };
        if (mixtureReynolds > 1e-30) {
            if (fabs(0 * ang + 1 * state.celula[ind].duto.teta) < 45. * std::numbers::pi / 180. && hol0 < 0.99 && hol0 > 0.01 && ind < state.ncel - 1) {
                gasFlowRate = (state.celula[ind].MC - state.celula[ind].Mliqini) / rgm;
                liquidFlowRate = state.celula[ind].Mliqini / rlm;

                estratificado testamapa(diameter, liquidFlowRate, gasFlowRate, rlm, rgm, viscl1 / pow(10., 3.), viscg1 / pow(10., 3.), hol0,
                                        state.celula[ind].duto.teta, state.celula[ind].duto.rug / diameter);

                testamapa.mapaTD();
                xarr1 = testamapa.arr;
                if (xarr1 == -1) {
                    if (state.celula[ind].arranjo != 0) {
                        if (((state.celula[ind].arranjo != xarr1) || state.celula[ind].transic > 0)) {
                            if ((state.celula[ind].arranjo != xarr1) && state.celula[ind].transic > 0)
                                state.celula[ind].transic = 0;
                            state.celula[ind].transic++;
                            if (state.celula[ind].transic > 19)
                                state.celula[ind].transic = 0;
                        }
                    } else
                        state.celula[ind].transic = 0;
                    state.celula[ind].arranjo = xarr1 = testamapa.arr;
                    FlowPatternPair pair;
                    evaluateFlowPatternPair(state, ind, mix, pair);

                    blendBySuperficialVelocity(mix, pair, c0, ud);

                    if (state.celula[ind].transic > 0) {
                        c0 = (c0 * state.celula[ind].transic + state.celula[ind].c0 * (atenua - state.celula[ind].transic)) / atenua;
                        ud = (ud * state.celula[ind].transic + state.celula[ind].ud * (atenua - state.celula[ind].transic)) / atenua;
                    }
                }
            }
            if (xarr1 == 1) {

                arranjo testamapa2(diameter, liquidFlowRate / flowArea, gasFlowRate / flowArea, rlm, rgm, viscl1 / pow(10., 3.), viscg1 / pow(10., 3.), hol0,
                                   state.celula[ind].duto.teta, tensup1, state.arq.mapaArranjo, state.vg1dSP);
                xarr1 = testamapa2.verificaArr();

                evaluateDispersedOrAnnular(state, ind, mix, xarr1, c0, ud);

                if (fabs(gasFlowRate / state.celula[ind].duto.area) > 5. && voidFraction >= 0.75) {
                    atenua = 20;
                    if (state.selectors.CorreAnular == 3 && state.selectors.CorreDisper == 1)
                        atenua = 200;
                }
                if (state.celula[ind].arranjo != 0) {
                    if ((xarr1 != state.celula[ind].arranjo || state.celula[ind].transic > 0)) {
                        if (xarr1 != state.celula[ind].arranjo && state.celula[ind].transic > 0)
                            state.celula[ind].transic = 0;
                        state.celula[ind].transic++;
                        if (state.celula[ind].transic > atenua - 1)
                            state.celula[ind].transic = 0;
                    }
                } else
                    state.celula[ind].transic = 0;
                if (state.celula[ind].transic > 0) {
                    c0 = (c0 * state.celula[ind].transic + state.celula[ind].c0 * (atenua - state.celula[ind].transic)) / atenua;
                    ud = (ud * state.celula[ind].transic + state.celula[ind].ud * (atenua - state.celula[ind].transic)) / atenua;
                }
                state.celula[ind].arranjo = xarr1;
            }
            state.celula[ind].c0Spare = c0;
            state.celula[ind].udSpare = ud;
        }
    }
    applyNoSlipOverride(state.arq.escorregaTran, c0, ud);
}

void bufferedInitialization(const ClosureState &state, int ind, double &c0, double &ud) {
    c0 = 1.;
    ud = 0.;
    if (state.celula[ind].velPig < 0 && state.celula[ind].estadoPig == 1) {
        c0 = 1.;
        ud = 0.;
        state.celula[ind].arranjo = 1.;

    } else if ((state.celula[ind].acsr.tipo != kAccessoryPump || state.celula[ind].acsr.bcs.freqnova <= 1.)) {
        const double liquidHoldup = inletLiquidHoldup<BufferedSource>(state, ind);
        const double voidFraction = 1 - liquidHoldup;

        const double betI = state.celula[ind].betPigE; // beta doubt

        const double pmed = state.presE;
        const double tmed = state.tempE;

        const double correcHor = horizontalDriftSignOf(state, ind, ind);

        double rlm;
        double viscl1;
        double tensup1;
        if (state.celula[ind].MliqiniBuf < 0.) {
            rlm = (1 - betI) * state.celula[ind].flui.MasEspLiq(pmed, tmed) + betI * state.celula[ind].fluicol.MasEspFlu(pmed, tmed);
            viscl1 = (1 - betI) * state.celula[ind].flui.ViscOleo(pmed, tmed) + betI * state.celula[ind].fluicol.VisFlu(pmed, tmed);
            tensup1 = (1 - betI) * state.celula[ind].flui.TensSuper(pmed, tmed) + betI * state.celula[ind].fluicol.TensSuper(pmed, tmed);
        } else {
            rlm = (1 - betI) * (*state.celula[ind].fluiL).MasEspLiq(pmed, tmed) + betI * state.celula[ind].fluicol.MasEspFlu(pmed, tmed);
            viscl1 = (1 - betI) * (*state.celula[ind].fluiL).ViscOleo(pmed, tmed) + betI * state.celula[ind].fluicol.VisFlu(pmed, tmed);
            tensup1 = (1 - betI) * (*state.celula[ind].fluiL).TensSuper(pmed, tmed) + betI * state.celula[ind].fluicol.TensSuper(pmed, tmed);
        }

        double rgm;
        double viscg1;
        if ((state.celula[ind].MCBuf - state.celula[ind].MliqiniBuf) < 0.) {
            rgm = state.celula[ind].flui.MasEspGas(pmed, tmed);
            viscg1 = state.celula[ind].flui.ViscGas(pmed, tmed);
        } else {
            rgm = (*state.celula[ind].fluiL).MasEspGas(pmed, tmed);
            viscg1 = (*state.celula[ind].fluiL).ViscGas(pmed, tmed);
        }

        auto [gasFlowRate, liquidFlowRate, diameter, flowArea, mixtureReynolds, liquidReynolds] =
            flowScalesOf<BufferedSource>(state, ind,
                                {.rlm = rlm,
                                 .gasDensity = rgm,
                                 .viscl1 = viscl1,
                                 .gasViscosity = viscg1,
                                 .liquidHoldup = liquidHoldup});

        int xarr1 = 1;
        double dtot = state.celula[ind].dxL + state.celula[ind].dx;
        double razL = state.celula[ind].dxL;
        double raz = state.celula[ind].dx;
        double ang = (raz * state.celula[ind].dutoL.teta + razL * state.celula[ind].duto.teta) / dtot;
        double atenua = 20.;
        const MixtureProperties mix{
            .rlm = rlm,
            .gasDensity = rgm,
            .tensup1 = tensup1,
            .voidFraction = voidFraction,
            .gasFlowRate = gasFlowRate,
            .liquidFlowRate = liquidFlowRate,
            .diameter = diameter,
            .flowArea = flowArea,
            .mixtureReynolds = mixtureReynolds,
            .liquidReynolds = liquidReynolds,
            .ang = ang,
            .correcHor = correcHor,
        };
        if (mixtureReynolds > 1e-30) {
            if (fabs(0 * ang + 1 * state.celula[ind].duto.teta) < 45. * std::numbers::pi / 180. && liquidHoldup < 0.99 && liquidHoldup > 0.01 && ind < state.ncel - 1) {
                gasFlowRate = (state.celula[ind].MCBuf - state.celula[ind].MliqiniBuf) / rgm;
                liquidFlowRate = state.celula[ind].MliqiniBuf / rlm;

                xarr1 = state.celula[ind].arranjo;
                if (xarr1 == -1) {

                    FlowPatternPair pair;
                    evaluateFlowPatternPair(state, ind, mix, pair);

                    blendBySuperficialVelocity(mix, pair, c0, ud);

                    if (state.celula[ind].transic > 0) {
                        c0 = (c0 * state.celula[ind].transic + state.celula[ind].c0 * (atenua - state.celula[ind].transic)) / atenua;
                        ud = (ud * state.celula[ind].transic + state.celula[ind].ud * (atenua - state.celula[ind].transic)) / atenua;
                    }
                }
            }
            if (xarr1 != -1) {

                evaluateDispersedOrAnnular(state, ind, mix, xarr1, c0, ud);
                if (fabs(gasFlowRate / state.celula[ind].duto.area) > 5. && voidFraction >= 0.75) {
                    atenua = 20;
                    if (state.selectors.CorreAnular == 3 && state.selectors.CorreDisper == 1)
                        atenua = 200;
                }

                if (state.celula[ind].transic > 0) {
                    c0 = (c0 * state.celula[ind].transic + state.celula[ind].c0 * (atenua - state.celula[ind].transic)) / atenua;
                    ud = (ud * state.celula[ind].transic + state.celula[ind].ud * (atenua - state.celula[ind].transic)) / atenua;
                }
                state.celula[ind].arranjo = xarr1;
            }
            state.celula[ind].c0Spare = c0;
            state.celula[ind].udSpare = ud;
        }
    }
    applyNoSlipOverride(state.arq.escorregaTran, c0, ud);
}

void steadyState(const ClosureState &state, int ind, double &c0, double &ud) {

    c0 = 1.;
    ud = 0.;
    if (state.celula[ind].acsr.tipo != kAccessoryPump || state.celula[ind].acsr.bcs.freqnova <= 1.) {
        double razdx = state.celula[ind].dx / (state.celula[ind].dx + state.celula[ind].dxL);
        double razdx0;
        if (ind > 0)
            razdx0 = state.celula[ind - 1].dx / (state.celula[ind - 1].dx + state.celula[ind - 1].dxL);
        else
            razdx0 = razdx;
        const double hol0 = 1. - state.celula[ind].alf;
        const double voidFraction = 1 - hol0;

        const double betI = state.celula[ind].betL;

        double pmed;
        double pmed0 = 0.;

        pmed = state.celula[ind].presaux;
        if (ind > 0)
            pmed0 = state.celula[ind - 1].presaux;
        else
            pmed0 = state.celula[ind].presaux;
        double tmed;
        if (state.iterperm != 0 && state.arq.AceleraConvergPerm == 0)
            tmed = razdx * state.celula[ind].temp + (1 - razdx) * state.celula[ind].tempL;
        else
            tmed = state.celula[ind - 1].temp;
        double tmed0;
        if (ind > 0 && state.arq.AceleraConvergPerm == 0)
            tmed0 = razdx0 * state.celula[ind - 1].temp + (1 - razdx0) * state.celula[ind - 1].tempL;
        else
            tmed0 = tmed;

        double correcHor = 1.;
        if (fabs(state.celula[ind].duto.teta) < 1e-10) {
            if (state.celula[ind].angEsq < 0 && state.celula[ind].angDir < 0)
                correcHor = -1.;
            else if (state.celula[ind].angEsq > 0 && state.celula[ind].angDir > 0)
                correcHor = 1.;
        }

        double rlm;
        double viscl1;
        double tensup1;
        if (ind > 0)
            rlm = (1 - betI) * state.celula[ind - 1].flui.MasEspLiq(pmed0, tmed0) + betI * state.celula[ind - 1].fluicol.MasEspFlu(pmed0, tmed0);
        else
            rlm = (1 - betI) * (*state.celula[ind].fluiL).MasEspLiq(pmed, tmed) + betI * state.celula[ind].fluicol.MasEspFlu(pmed, tmed);

        viscl1 = (1 - betI) * (*state.celula[ind].fluiL).ViscOleo(pmed0, tmed0) + betI * state.celula[ind].fluicol.VisFlu(pmed0, tmed0);
        tensup1 = (1 - betI) * (*state.celula[ind].fluiL).TensSuper(pmed, tmed) + betI * state.celula[ind].fluicol.TensSuper(pmed, tmed);

        double rgm;
        double viscg1;
        if (ind > 0)
            rgm = state.celula[ind - 1].flui.MasEspGas(pmed0, tmed0);
        else
            rgm = (*state.celula[ind].fluiL).MasEspGas(pmed, tmed);
        viscg1 = (*state.celula[ind].fluiL).ViscGas(pmed, tmed);

        auto [gasFlowRate, liquidFlowRate, diameter, flowArea, mixtureReynolds, liquidReynolds] =
            flowScalesOf<SteadyStateSource>(state, ind,
                                {.rlm = rlm,
                                 .gasDensity = rgm,
                                 .viscl1 = viscl1,
                                 .gasViscosity = viscg1,
                                 .liquidHoldup = hol0});

        int xarr1 = 1;
        double dtot = state.celula[ind].dxL + state.celula[ind].dx;
        double razL = state.celula[ind].dxL;
        double raz = state.celula[ind].dx;
        double ang = (razL * state.celula[ind].dutoL.teta + raz * state.celula[ind].duto.teta) / dtot;
        double sinalAng = 1.;
        if (fabs(state.celula[ind].MC) > 1e-15)
            sinalAng = state.celula[ind].MC / fabs(state.celula[ind].MC);
        if (rgm < 0.9 * rlm) {
        const MixtureProperties mix{
            .rlm = rlm,
            .gasDensity = rgm,
            .tensup1 = tensup1,
            .voidFraction = voidFraction,
            .gasFlowRate = gasFlowRate,
            .liquidFlowRate = liquidFlowRate,
            .diameter = diameter,
            .flowArea = flowArea,
            .mixtureReynolds = mixtureReynolds,
            .liquidReynolds = liquidReynolds,
            .ang = ang,
            .correcHor = correcHor,
        };
            if (mixtureReynolds > 1e-30) {
                if (fabs(0 * ang + sinalAng * state.celula[ind].duto.teta) < 45. * std::numbers::pi / 180. && hol0 < 0.99 && hol0 > 0.01 && ind < state.ncel - 1) {
                    gasFlowRate = fabs(state.celula[ind].MC - state.celula[ind].Mliqini) / rgm;
                    liquidFlowRate = fabs(state.celula[ind].Mliqini) / rlm;

                    estratificado testamapa(diameter, liquidFlowRate, gasFlowRate, rlm, rgm, viscl1 / pow(10., 3.), viscg1 / pow(10., 3.), hol0,
                                            sinalAng * state.celula[ind].duto.teta, state.celula[ind].duto.rug / diameter);

                    testamapa.mapaTD();
                    xarr1 = testamapa.arr;
                    if (xarr1 == -1) {
                        if (((state.celula[ind].arranjo != xarr1) || state.celula[ind].transic > 0)) {
                            if ((state.celula[ind].arranjo != xarr1) && state.celula[ind].transic > 0)
                                state.celula[ind].transic = 0;
                            state.celula[ind].transic++;
                            if (state.celula[ind].transic > 19)
                                state.celula[ind].transic = 0;
                        }
                        state.celula[ind].arranjo = xarr1 = testamapa.arr;
                        if (ind > 0) {
                            state.celula[ind - 1].arranjoR = testamapa.arr;
                            state.celula[ind - 1].perdaEstratL = testamapa.fatorperdaLiq;
                            state.celula[ind - 1].perdaEstratG = testamapa.fatorperdaGas;
                        }

                        FlowPatternPair pair;
                        evaluateFlowPatternPair(state, ind, mix, pair);

                        blendBySuperficialVelocity(mix, pair, c0, ud);
                    }
                }
                if (xarr1 == 1) {

                    arranjo testamapa2(diameter, liquidFlowRate / flowArea, gasFlowRate / flowArea, rlm, rgm, viscl1 / pow(10., 3.), viscg1 / pow(10., 3.), hol0,
                                       sinalAng * state.celula[ind].duto.teta, tensup1, state.arq.mapaArranjo, state.vg1dSP);
                    xarr1 = testamapa2.verificaArr();

                    evaluateDispersedOrAnnular(state, ind, mix, xarr1, c0, ud);
                    state.celula[ind].arranjo = xarr1;
                    if (ind > 0)
                        state.celula[ind - 1].arranjoR = xarr1;
                }
                state.celula[ind].c0Spare = c0;
                state.celula[ind].udSpare = ud;
            }
        } else {
            c0 = 1.;
            ud = 0.;
            state.celula[ind].arranjo = 1;
            if (ind > 0)
                state.celula[ind - 1].arranjoR = 1;
            state.celula[ind].c0Spare = c0;
            state.celula[ind].udSpare = ud;
        }
    }
    applyNoSlipOverride(state.arq.escorregaPerm, c0, ud);
}

}  // namespace coefficient
}  // namespace driftflux
