#include "SisProdTransient.h"
#include "DriftFluxClosure.h"
#include "SisProdSources.h"
#include "SisProdThermalInternal.h"
#include "TransientKineticResponse.h"
#include "TransientTemperatureUpdate.h"

#include "SisProdConstants.h"

#include "Leitura.h"
#include "celula3.h"
#include "solver3DPoisson.h"
#include "solverPoissonAxiSim.h"
#include "dados1PoissonAxiSim.h"
#include "UnitConversions.h"

#include <math.h>
#include <numbers>

namespace sisprod::thermal {
namespace {

template <typename Axis>
[[nodiscard]] int bracketingIndex(double value, int ndiv, Axis &&axis,
                                  int descendProbeOffset) {
    int index = 0;
    int e = 1;
    int d = ndiv + 1;
    while (e <= d) {
        const int m = (e + d) / 2;
        if (m == 1) {
            index = m;
            break;
        } else if (m == ndiv + 1 && axis(m) == value) {
            index = m - 1;
            break;
        }
        if (axis(m) > value && axis(m - 1) <= value) {
            index = m - 1;
            break;
        }
        if (axis(m + descendProbeOffset) < value)
            e = m + 1;
        else
            d = m - 1;
    }
    return index;
}

[[nodiscard]] SourceEnthalpy sourceEnthalpyOf(const ThermalState &state, int i) {
    Cel &cell = state.celula[i];
    double tfonte = cell.temp;
    double hgF;
    double hlF;
    double hcF = 0.;

    if (cell.acsr.tipo == kAccessoryGasInjection) {
        tfonte = cell.acsr.injg.temp;
        hgF = cell.acsr.injg.FluidoPro.EntalpGas(cell.pres, tfonte);
        hlF = 0;
        hcF = 0;
    } else if (cell.acsr.tipo == kAccessoryLiquidInjection) {
        tfonte = cell.acsr.injl.temp;
        hgF = cell.acsr.injl.FluidoPro.EntalpGas(cell.pres, tfonte);
        hlF = cell.acsr.injl.FluidoPro.EntalpLiq(cell.pres, tfonte);
        hcF = cell.acsr.injl.fluidocol.CalorLiq(cell.pres, tfonte) * tfonte;
    } else if (cell.acsr.tipo == kAccessoryInflowPerformance) {
        tfonte = cell.acsr.ipr.Tres;
        hgF = cell.acsr.ipr.FluidoPro.EntalpGas(cell.pres, tfonte);
        hlF = cell.acsr.ipr.FluidoPro.EntalpLiq(cell.pres, tfonte);
        hcF = 0;
    } else if (cell.acsrL != 0) {
        return upstreamSourceEnthalpyOf(state, i);
    } else {
        hgF = 0.;
        hlF = 0.;
    }
    return SourceEnthalpy{.hgF = hgF,
                          .hlF = hlF,
                          .hcF = hcF};
}

[[nodiscard]] bool accessoryImposesPressureJump(const ThermalState &state,
                                                int i) {
    Cel &cell = state.celula[i];
    return (cell.acsr.tipo == kAccessoryChoke &&
            cell.acsr.chk.AreaGarg <=
                (1e-3 + state.arq.master1.razareaativ) *
                    cell.duto.area) ||
           (cell.acsr.tipo == kAccessoryPump &&
            cell.acsr.bcs.freq > 0) ||
           (cell.acsr.tipo == kAccessoryVolumetricPump &&
            cell.acsr.bvol.freq > 0.) ||
           (cell.acsr.tipo == 7 &&
            fabs(cell.acsr.delp) > 0.) ||
           (cell.acsr.tipo == kAccessoryMultiPump &&
            cell.acsr.multibcs.freq > 0);
}

[[nodiscard]] CellFlowBasis cellFlowBasisOf(const ThermalState &state, int cellIndex) {
    SimulationContext &globals = *state.vg1dSP;
    Cel &cell = state.celula[cellIndex];
    const bool cellHasGas = cell.alf > globals.localtiny;
    const bool cellHasLiquid = cell.alf < 1. - globals.localtiny;
    double diameter = cell.duto.a;
    double flowArea = 0.25 * std::numbers::pi * diameter * diameter;
    double meanVoidFraction = cell.alf;
    double betmed = cell.bet;
    const bool useCellFlow =
        cellIndex > 0 &&
        (state.celula[cellIndex - 1].acsr.tipo != kAccessoryChoke ||
         state.celula[cellIndex - 1].acsr.chk.AreaGarg >
             (1e-3 + state.arq.master1.razareaativ) * state.celula[cellIndex - 1].duto.area);
    const Cel &donor = useCellFlow || cellIndex == state.ncel
                           ? cell
                           : state.celula[cellIndex + 1];
    const double meanSuperficialGasVelocity = cellHasGas ? donor.QG / flowArea : 0.;
    const double meanSuperficialLiquidVelocity = cellHasLiquid ? donor.QL / flowArea : 0.;
    return CellFlowBasis{.area = flowArea,
                         .alfmed = meanVoidFraction,
                         .betmed = betmed,
                         .ugsmed = meanSuperficialGasVelocity,
                         .ulsmed = meanSuperficialLiquidVelocity};
}

[[nodiscard]] TemperatureTransport temperatureTransportOf(const ThermalState &state,
                                                          int cellIndex) {
    const Cel &cell = state.celula[cellIndex];
    const CellFlowBasis flow = cellFlowBasisOf(state, cellIndex);
    const double liquidDensity = (1. - flow.betmed) * cell.rpC + flow.betmed * cell.rcC;
    const double cpl = (1. - flow.betmed) * cell.flui.CalorLiq(cell.presini, cell.temp) +
                                      flow.betmed * cell.fluicol.CalorLiq(cell.presini, cell.temp);
    const double gasSpecificHeat = cell.flui.CalorGas(cell.presini, cell.temp);
    const double cvg = cell.flui.CalorGasVolMod(cell.presini, cell.temp, cell.rgC);
    const double coefTempo = (liquidDensity * (1 - flow.alfmed) * cpl +
                                    cell.rgC * flow.alfmed * cvg) * flow.area;
    const double spatialCoefficient = (liquidDensity * flow.ulsmed * cpl +
                                       cell.rgC * flow.ugsmed * gasSpecificHeat) * flow.area;
    return TemperatureTransport{.flow = flow,
                                .liquidDensity = liquidDensity,
                                .cpl = cpl,
                                .cpg = gasSpecificHeat,
                                .coefTempo = coefTempo,
                                .spatialCoefficient = spatialCoefficient};
}


TemperatureBalance prepareTemperatureBalance(const ThermalState &state,
                                             int i,
                                             int steadyStateMode,
                                             const TemperatureTransport &transport) {
    Cel &cell = state.celula[i];
    double dx = cell.dx;
    double dxmed;
    if (i > 0)
        dxmed = 0.5 * (cell.dx + state.celula[i - 1].dx);
    else
        dxmed = 0.5 * cell.dx;
    const CellFlowBasis &basis = transport.flow;
    const double area = basis.area;
    const double alfmed = basis.alfmed;
    const double betmed = basis.betmed;
    const double ugsmed = basis.ugsmed;
    const double ulsmed = basis.ulsmed;
    double JmixRef = fabs(ugsmed) + fabs(ulsmed);
    double rp = cell.rpC;
    double rc = cell.rcC;
    double rhol = transport.liquidDensity;
    double rhog = cell.rgC;
    double cpl = transport.cpl;
    double cpg = transport.cpg;
    double liquidJouleThomson = (1. - betmed) * cell.flui.JTL(cell.presini, cell.temp) - betmed / rc;
    double gasJouleThomson = cell.flui.JTG(cell.presini, cell.temp, cell.rgC);
    double hidro = (rhol * ulsmed + rhog * ugsmed) * area * kGravity * sin(cell.duto.teta);

    cell.calor.Tint = cell.temp;
    if (i > 0)
        cell.calor.dtL = cell.temp - state.celula[i - 1].tempini;
    else
        cell.calor.dtL = 0;
    cell.calor.Vint = ugsmed + ulsmed;
    cell.calor.dt = cell.dt;
    double condliq = (1. - betmed) * cell.flui.CondLiq(cell.presini, cell.temp) + betmed * cell.fluicol.CondLiq(cell.presini, cell.temp);
    cell.calor.kint = condliq * (1 - alfmed) + cell.flui.CondGas(cell.presini, cell.temp) * alfmed;
    cell.calor.cpint = cpl * (1 - alfmed) + cpg * alfmed;
    cell.calor.rhoint = rhol * (1 - alfmed) + rhog * alfmed;
    double viscliq = (1. - betmed) * cell.mipC + betmed * cell.micC;
    cell.calor.viscint = viscliq * (1 - alfmed) * units::kPascalSecondPerCentipoise + cell.migC * alfmed * units::kPascalSecondPerCentipoise;
    double dtemp = cell.temp * 0.01;
    if (fabs(cell.temp) < 1e-15)
        dtemp = 0.1;
    double rholdT = (1. - betmed) * cell.flui.MasEspLiq(cell.presini, cell.temp + dtemp) +
                                 betmed * cell.fluicol.MasEspFlu(cell.presini, cell.temp + dtemp) - rhol;
    double rhogdT = cell.flui.MasEspGas(cell.presini, cell.temp + dtemp) - rhog;
    cell.calor.betint = -(1 / cell.calor.rhoint) * (rholdT * (1 - alfmed) + rhogdT * alfmed) / (dtemp);
    const double fluxcal = temperatureHeatFluxOf(state, i, steadyStateMode);

    cell.fluxcalmed = fluxcal;

    double coefPresTempo;
    coefPresTempo = -cell.flui.CalorGasPresMod(cell.presini, cell.temp) * (rhog * alfmed * area);
    double coefdxP = (rhol * ulsmed * liquidJouleThomson + rhog * ugsmed * gasJouleThomson) * area;

    return TemperatureBalance{
        .dx = dx,
        .dxmed = dxmed,
        .area = area,
        .alfmed = alfmed,
        .betmed = betmed,
        .ugsmed = ugsmed,
        .ulsmed = ulsmed,
        .JmixRef = JmixRef,
        .rp = rp,
        .rc = rc,
        .rhol = rhol,
        .hidro = hidro,
        .fluxcal = fluxcal,
        .coefTempo = transport.coefTempo,
        .coefPresTempo = coefPresTempo,
        .temperatureSpatialCoefficient = transport.spatialCoefficient,
        .coefdxP = coefdxP,
    };
}

double computeKineticTemperatureTerm(const ThermalState &state, int cellIndex,
                                     TemperatureBalance &balance) {
    Cel &cell = state.celula[cellIndex];
    double cinetico = 0;
    double leftFaceMeanGasVelocity = 0;
    double leftFaceMeanLiquidVelocity = 0;
    double ugmed = 0;
    double ulmed = 0;
    double ugmedini = 0;
    double ulmedini = 0;
    const bool ordinaryAccessories = cellIndex < state.ncel - 1 &&
                                     cell.acsr.tipo == kAccessoryNone &&
                                     state.celula[cellIndex + 1].acsr.tipo == kAccessoryNone;
    if (!detail::includesTransientKineticWork(cellIndex, state.ncel, ordinaryAccessories,
                                            state.chokeSup.AreaGarg, state.chokeSup.AreaTub))
        return cinetico;
    Cel &rightCell = state.celula[cellIndex + 1];

    double dxCin = cell.dx;
    double diaaux = cell.duto.a;
    double areaaux = 0.25 * std::numbers::pi * diaaux * diaaux;

    double rpcin = rightCell.rpCi;
    double rccin = rightCell.rcCi;
    double rholcin = (1. - balance.betmed) * rpcin + balance.betmed * rccin;
    double rhogcin = rightCell.rgCi;

    double alf;
    double alfini;

    balance.ugsmed = rightCell.QG / balance.area;
    balance.ulsmed = rightCell.QL / balance.area;

    if (rightCell.QG > 0)
        alf = cell.alf;
    else
        alf = rightCell.alf;

    if (rightCell.QGini > 0)
        alfini = cell.alfini;
    else
        alfini = rightCell.alfini;

    double alf0;
    if (cell.QG > 0)
        alf0 = cellIndex > 0 ? state.celula[cellIndex - 1].alf : cell.alfL;
    else
        alf0 = cell.alf;

    if (alf0 > 1e-2) {
        leftFaceMeanGasVelocity = cell.QG / (areaaux);
        leftFaceMeanGasVelocity /= alf0;
    }

    if (alf0 < 1. - 1e-2) {
        leftFaceMeanLiquidVelocity = cell.QL / (areaaux);
        leftFaceMeanLiquidVelocity /= (1. - alf0);
    }

    if (alf > 1e-2) {
        ugmed = balance.ugsmed;
        ugmed /= alf;
    }

    if (alf < 1. - 1e-2) {
        ulmed = balance.ulsmed;
        ulmed /= (1. - alf);
    }

    if (alfini > 1e-2) {

        ugmedini = rightCell.QGini / (areaaux);
        ugmedini /= alfini;
    }

    if (alfini < 1. - 1e-2) {

        ulmedini = rightCell.QLini / (areaaux);
        ulmedini /= (1. - alfini);
    }
    // Velocities below 1e-5 m/s are taken as zero, together with the velocity they are
    // compared with.
    if (fabs(ugmed) < 1e-5 || fabs(ugmedini) < 1e-5) {
        ugmed = 0.;
        ugmedini = 0.;
    }
    if (fabs(ugmed) < 1e-5 || fabs(leftFaceMeanGasVelocity) < 1e-5) {
        ugmed = 0.;
        leftFaceMeanGasVelocity = 0.;
    }
    if (fabs(ulmed) < 1e-5 || fabs(ulmedini) < 1e-5) {
        ulmed = 0.;
        ulmedini = 0.;
    }
    if (fabs(ulmed) < 1e-5 || fabs(leftFaceMeanLiquidVelocity) < 1e-5) {
        ulmed = 0.;
        leftFaceMeanLiquidVelocity = 0.;
    }

    cinetico = rholcin * (1. - alf) * areaaux * (0.5 * (ulmed * ulmed - ulmedini * ulmedini)) / cell.dt +
                  rhogcin * alf * areaaux * (0.5 * (ugmed * ugmed - ugmedini * ugmedini)) / cell.dt +
                  ((rightCell.MC - rightCell.Mliqini) * ugmed * (ugmed - leftFaceMeanGasVelocity) / dxCin +
                   rightCell.Mliqini * ulmed * (ulmed - leftFaceMeanLiquidVelocity) / dxCin);

    return cinetico;
}

void clearSourceSpecificHeats(double &cpgF,
                              double &razcpF,
                              double &cplF) {
    cpgF = 0.;
    razcpF = 1.;
    cplF = 0.;
}

TemperatureSourceTerms computeTemperatureSourceTerms(const ThermalState &state,
                                                     int cellIndex,
                                                     double dx) {
    Cel &cell = state.celula[cellIndex];
    double tfonte = cell.temp;
    double cpgF;
    double razcpF;
    double cplF;
    if (cell.acsr.tipo == kAccessoryGasInjection) {
        tfonte = cell.acsr.injg.temp;
        cpgF = cell.acsr.injg.FluidoPro.CalorGas(cell.presini, cell.temp);
        razcpF = cell.acsr.injg.FluidoPro.ConstAdG(cell.presini, cell.temp);
        cplF = 0.;
    } else if (cell.acsr.tipo == kAccessoryLiquidInjection) {
        tfonte = cell.acsr.injl.temp;
        cpgF = cell.acsr.injl.FluidoPro.CalorGas(cell.presini, cell.temp);
        razcpF = cell.acsr.injl.FluidoPro.ConstAdG(cell.presini, cell.temp);
        cplF = (1. - cell.acsr.injl.bet) * cell.acsr.injl.FluidoPro.CalorLiq(cell.presini, cell.temp) + cell.acsr.injl.bet * cell.acsr.injl.fluidocol.CalorLiq(cell.presini, cell.temp); //(1. - cell.acsr.injl.bet) * cell.acsr.injl.FluidoPro.CalorLiq(cell.pres, cell.temp)
    } else if (cell.acsr.tipo == kAccessoryMultipleSource) {
        tfonte = cell.acsr.injm.temp;
        cpgF = cell.acsr.injm.FluidoPro.CalorGas(cell.presini, cell.temp);
        razcpF = cell.acsr.injm.FluidoPro.ConstAdG(cell.presini, cell.temp);
        if ((cell.fontemassLR + cell.fontemassCR) > 0.) {
            double titbet = cell.fontemassCR / (cell.fontemassLR + cell.fontemassCR);
            cplF = (1. - titbet) * cell.acsr.injl.FluidoPro.CalorLiq(cell.presini, cell.temp) +
                                       titbet * cell.acsr.injl.fluidocol.CalorLiq(cell.presini, cell.temp);
        } else
            cplF = 0.;
    } else if (cell.acsr.tipo == kAccessoryInflowPerformance) {
        tfonte = cell.acsr.ipr.Tres;
        cpgF = cell.acsr.ipr.FluidoPro.CalorGas(cell.presini, cell.temp);
        razcpF = cell.acsr.ipr.FluidoPro.ConstAdG(cell.presini, cell.temp);
        cplF = cell.acsr.ipr.FluidoPro.CalorLiq(cell.presini, cell.temp);
    } else if (cell.acsr.tipo == kAccessoryRadialPorous) {
        tfonte = cell.acsr.radialPoro.tRes;
        cpgF = cell.acsr.radialPoro.flup.CalorGas(cell.presini, cell.temp);
        razcpF = cell.acsr.radialPoro.flup.ConstAdG(cell.presini, cell.temp);
        cplF = cell.acsr.radialPoro.flup.CalorLiq(cell.presini, cell.temp);
        // The liquid specific heat includes the free water produced by the reservoir.
        double cpaF = cell.acsr.radialPoro.fluc.CalorLiq(cell.presini, cell.temp);
        double beta = 0.;
        double fracA = cell.acsr.radialPoro.celula[0].AguaLivreFrac;
        double alfa = cell.acsr.radialPoro.celula[0].alf;
        if ((fracA + (1. - alfa) * (1. - fracA)) > 0.)
            beta = fracA / (fracA + (1. - alfa) * (1. - fracA));
        cplF = beta * cpaF + (1. - beta) * cplF;
    } else if (cell.acsr.tipo == kAccessoryLeak) {
        double betM = cell.acsr.fontechk.betISamb;
        double pamb = cell.acsr.fontechk.pamb;
        double tamb = cell.acsr.fontechk.tamb;
        cpgF = cell.acsr.fontechk.fluidoPamb.CalorGas(pamb, tamb);
        cplF = (1. - betM) * cell.acsr.fontechk.fluidoPamb.CalorLiq(pamb, tamb) + betM * cell.acsr.fontechk.fluidocol.CalorLiq(pamb, tamb);
        razcpF = cell.acsr.fontechk.fluidoPamb.ConstAdG(pamb, tamb);
        tfonte = cell.acsr.fontechk.tamb;
    } else if (cellIndex > 0 && cell.acsrL != 0 && cellIndex < state.ncel) {
        Cel &leftCell = state.celula[cellIndex - 1];
        if ((*cell.acsrL).tipo == kAccessoryChoke && (cell.fontemassLR + cell.fontemassCR + cell.fontemassGR) > 0.) {
            if ((*cell.acsrL).chk.AreaGarg < state.arq.master1.razareaativ * cell.dutoL.area && (*cell.acsrL).chk.AreaGarg > 1e-5 * cell.dutoL.area) {
                double tE = leftCell.tempini;
                double alfE = leftCell.alf;
                double betE = leftCell.bet;

                double rholp = leftCell.rpC;
                double rholc = leftCell.rcC;
                double rholmix = (1 - betE) * rholp + betE * rholc;

                double alfJ = cell.alf;
                double betJ = cell.bet;
                double rholpJ = cell.rpC;
                double rholcJ = cell.rcC;
                double rholmixJ = (1 - betJ) * rholpJ + betJ * rholcJ;

                double hidroM = sin(leftCell.duto.teta) * (0.5 * leftCell.dx) * (rholmix * (1 - alfE) + alfE * leftCell.rgC) * kGravity / 98600.;
                double hidroJ = sin(cell.duto.teta) * (0.5 * cell.dx) * (rholmixJ * (1 - alfJ) + alfJ * cell.rgC) * kGravity / 98600.;
                double tit = alfE * leftCell.rgC / (leftCell.rgC * alfE + rholmix * (1. - alfE));
                cpgF = leftCell.flui.CalorGas(leftCell.presini, leftCell.tempini);
                cplF = (1 - leftCell.bet) * leftCell.flui.CalorLiq(leftCell.presini, leftCell.tempini) + leftCell.bet * leftCell.fluicol.CalorLiq(leftCell.presini, leftCell.tempini);
                double jtlM = (1. - betE) * leftCell.flui.JTL(leftCell.presini - hidroM, leftCell.tempini) - betE / rholcJ; //(1. - betE) * leftCell.flui.JTL(leftCell.pres - hidroM, leftCell.temp)
                double jtgM = leftCell.flui.JTG(leftCell.presini - hidroM, leftCell.tempini);
                tfonte = tE + ((1. - tit) * jtlM / cplF + tit * jtgM / cpgF) *
                                                              (cell.pres + hidroJ - leftCell.pres - hidroM) * 98066.52;

                razcpF = leftCell.flui.ConstAdG(leftCell.presini, leftCell.tempini);

            } else {
                cpgF = leftCell.flui.CalorGas(leftCell.presini, leftCell.tempini);
                cplF = (1 - leftCell.bet) * leftCell.flui.CalorLiq(leftCell.presini, leftCell.tempini) + leftCell.bet * leftCell.fluicol.CalorLiq(leftCell.presini, leftCell.tempini);
                tfonte = cell.temp;
                razcpF = leftCell.flui.ConstAdG(leftCell.presini, leftCell.tempini);
            }
        } else if ((*cell.acsrL).tipo == kAccessoryVolumetricPump) {
            double betM = leftCell.bet;
            cpgF = leftCell.flui.CalorGas(leftCell.presini, leftCell.tempini);
            cplF = (1. - betM) * leftCell.flui.CalorLiq(leftCell.presini, leftCell.tempini) + betM * leftCell.fluicol.CalorLiq(leftCell.presini, leftCell.tempini);
            razcpF = leftCell.flui.ConstAdG(leftCell.presini, leftCell.tempini);
            double n = (*cell.acsrL).bvol.npoli;
            double ypres = (cell.pres) / (leftCell.pres);
            tfonte = leftCell.tempini * pow(ypres, (n - 1) / n);
        } else {
            cpgF = cell.flui.CalorGas(cell.presini, cell.temp);
            razcpF = cell.flui.ConstAdG(cell.presini, cell.temp);
            cplF = (1 - cell.bet) * cell.flui.CalorLiq(cell.presini, cell.temp) +
                   cell.bet * cell.fluicol.CalorLiq(cell.presini, cell.temp);
        }
    } else if (cellIndex == state.ncel && (cell.fontemassLR + cell.fontemassCR + cell.fontemassGR) > 0.) {
        if ((*state.vg1dSP).chaverede == 0 || state.noextremo == 1 || (*state.vg1dSP).chaveRedeParalela == 1)
            tfonte = cell.calor.Textern1;
        else
            tfonte = state.tGSup;
        cpgF = cell.flui.CalorGas(cell.presini, tfonte);
        double betM = 0.;
        if (fabs(cell.fontemassCR) > 1e-15)
            betM = cell.fontemassCR /
                   (cell.fontemassCR + cell.fontemassLR);
        cplF = (1. - betM) * cell.flui.CalorLiq(cell.presini, tfonte) + betM * cell.fluicol.CalorLiq(cell.presini, tfonte);
        razcpF = cell.flui.ConstAdG(cell.pres, tfonte);
    } else {
        clearSourceSpecificHeats(cpgF, razcpF,
                                 cplF);
    }

    double fontemassL = 0;
    if (cell.fontemassLR > 0.)
        fontemassL = cell.fontemassLR / dx;
    if (cell.fontemassCR > 0.)
        fontemassL += cell.fontemassCR / dx;
    fontemassL *= (cplF) * (tfonte - cell.temp);

    double fontemassG = cell.fontemassGR / dx;
    if (fontemassG > 0.)
        fontemassG *= (cpgF) * (tfonte - cell.temp);
    else
        fontemassG = 0;

    return TemperatureSourceTerms{
        .fontemassG = fontemassG,
        .fontemassL = fontemassL,
    };
}

TemperatureSourceTerms computeThermalMassTransferSourceTerms(
    const ThermalState &state, int i, double dx) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    double tfonte = cell.temp;
    double cpgF;
    double razcpF = 0.;
    double cplF;
    if (cell.acsr.tipo == kAccessoryGasInjection) {
        tfonte = cell.acsr.injg.temp;
        cpgF = cell.acsr.injg.FluidoPro.CalorGas(cell.pres, cell.temp);
        razcpF = cell.acsr.injg.FluidoPro.ConstAdG(cell.pres, cell.temp);
        cplF = 0.;
    } else if (cell.acsr.tipo == kAccessoryLiquidInjection) {
        tfonte = cell.acsr.injl.temp;
        cpgF = cell.acsr.injl.FluidoPro.CalorGas(cell.pres, cell.temp);
        razcpF = cell.acsr.injl.FluidoPro.ConstAdG(cell.pres, cell.temp);
        cplF = (1. - cell.acsr.injl.bet) * cell.acsr.injl.FluidoPro.CalorLiq(cell.pres, cell.temp) + cell.acsr.injl.bet * cell.acsr.injl.fluidocol.CalorLiq(cell.pres, cell.temp);
    } else if (cell.acsr.tipo == kAccessoryInflowPerformance) {
        tfonte = cell.acsr.ipr.Tres;
        cpgF = cell.acsr.ipr.FluidoPro.CalorGas(cell.pres, cell.temp);
        razcpF = cell.acsr.ipr.FluidoPro.ConstAdG(cell.pres, cell.temp);
        cplF = cell.acsr.ipr.FluidoPro.CalorLiq(cell.pres, cell.temp);
    } else if (cell.acsrL != 0) {
        if ((*cell.acsrL).tipo == kAccessoryChoke) {
            if ((*cell.acsrL).chk.AreaGarg < state.arq.master1.razareaativ * cell.dutoL.area && (*cell.acsrL).chk.AreaGarg > 1e-5 * cell.dutoL.area) {
                double tE = leftCell.temp;
                double alfE = leftCell.alf;
                double betE = leftCell.bet;

                double rholp = leftCell.flui.MasEspLiq(leftCell.pres, leftCell.temp);
                double rholc = leftCell.fluicol.MasEspFlu(leftCell.pres, leftCell.temp);
                double rholmix = (1 - betE) * rholp + betE * rholc;

                double alfJ = cell.alf;
                double betJ = cell.bet;
                double rholpJ = cell.flui.MasEspLiq(cell.pres, cell.temp);
                double rholcJ = cell.fluicol.MasEspFlu(cell.pres, cell.temp);
                double rholmixJ = (1 - betJ) * rholpJ + betJ * rholcJ;

                double hidroM = sin(leftCell.duto.teta) * (0.5 * leftCell.dx) * (rholmix * (1 - alfE) + alfE * leftCell.flui.MasEspGas(leftCell.pres, leftCell.temp)) * kGravity / 98600.;
                double hidroJ = sin(cell.duto.teta) * (0.5 * cell.dx) * (rholmixJ * (1 - alfJ) + alfJ * cell.flui.MasEspGas(cell.pres, cell.temp)) * kGravity / 98600.;

                double tit = alfE * leftCell.flui.MasEspGas(leftCell.pres, leftCell.temp) / (leftCell.flui.MasEspGas(leftCell.pres, leftCell.temp) * alfE + rholmix * (1. - alfE));

                double jtlM = (1. - betE) * leftCell.flui.JTL(leftCell.pres - hidroM, leftCell.temp) - betE / rholcJ;
                double jtgM = leftCell.flui.JTG(leftCell.pres - hidroM, leftCell.temp);
                tfonte = tE + ((1. - tit) * jtlM + tit * jtgM) * (cell.pres + hidroJ - leftCell.pres - hidroM);

                cpgF = leftCell.flui.CalorGas(leftCell.pres, leftCell.temp);
                cplF = (1 - leftCell.bet) * leftCell.flui.CalorLiq(leftCell.pres, leftCell.temp) + leftCell.bet * leftCell.fluicol.CalorLiq(leftCell.pres, leftCell.temp);
                razcpF = leftCell.flui.ConstAdG(leftCell.pres, leftCell.temp);

            } else {
                cpgF = leftCell.flui.CalorGas(leftCell.pres, leftCell.temp);
                cplF = (1 - leftCell.bet) * leftCell.flui.CalorLiq(leftCell.pres, leftCell.temp) + leftCell.bet * leftCell.fluicol.CalorLiq(leftCell.pres, leftCell.temp);
                tfonte = cell.temp;
                razcpF = leftCell.flui.ConstAdG(leftCell.pres, leftCell.temp);
            }
        } else if ((*cell.acsrL).tipo == kAccessoryVolumetricPump) {
            double betM = leftCell.bet;
            cpgF = leftCell.flui.CalorGas(leftCell.pres, leftCell.temp);
            cplF = (1. - betM) * leftCell.flui.CalorLiq(leftCell.pres, leftCell.temp) + betM * leftCell.fluicol.CalorLiq(leftCell.pres, leftCell.temp);
            double n = (*cell.acsrL).bvol.npoli;
            double ypres = (cell.pres) / (leftCell.pres);
            tfonte = leftCell.temp * pow(ypres, (n - 1) / n);
        } else {
            clearSourceSpecificHeats(cpgF, razcpF,
                                     cplF);
        }
    } else {
        clearSourceSpecificHeats(cpgF, razcpF,
                                 cplF);
    }

    double fontemassL = 0;
    if (cell.fontemassLR > 0.)
        fontemassL = cell.fontemassLR / dx;
    if (cell.fontemassCR > 0.)
        fontemassL += cell.fontemassCR / dx;
    fontemassL *= (cplF) * (tfonte - cell.temp);

    double fontemassG = cell.fontemassGR / dx;
    if (fontemassG > 0.)
        fontemassG *= (cpgF / razcpF) * (tfonte - cell.temp);
    else
        fontemassG = 0;

    return TemperatureSourceTerms{
        .fontemassG = fontemassG,
        .fontemassL = fontemassL,
    };
}

MassTransferFaceState initializeDistributedMassTransferInlet(
    const ThermalState &state, const ThermalDependencies &dependencies, int i) {
    double inletLiquidDensity;
    double inletOilVolumeFactor;
    double inletSolutionGasRatio;
    double inletSolutionGasPressureDerivative;
    Cel &cell = state.celula[i];
    state.celula[0].transmassLini = state.celula[0].transmassL;
    state.celula[0].transmassL = 0.;
    sources::renewSourceTerms(dependencies.sources, i);
    state.celula[1].fontemassLLini = state.celula[1].fontemassLL;
    state.celula[1].fontemassLL = state.celula[0].fontemassLR;
    state.celula[1].fontemassCLini = state.celula[1].fontemassCL;
    state.celula[1].fontemassCL = state.celula[0].fontemassCR;
    state.celula[1].fontemassGLini = state.celula[1].fontemassGL;
    state.celula[1].fontemassGL = state.celula[0].fontemassGR;
    inletLiquidDensity =
        (1 - cell.bet) *
            cell.flui.MasEspLiq(
                cell.pres, cell.temp) +
        cell.bet *
            cell.fluicol.MasEspFlu(
                cell.pres, cell.temp);
    inletOilVolumeFactor = cell.flui.BOFunc(
        cell.pres, cell.temp);
    inletSolutionGasRatio = cell.flui.RS(
        cell.pres, cell.temp);
    if (state.arq.flashCompleto != 2 || state.arq.miniTabAtraso > 0) {
        double boL0 = cell.flui.BOFunc(
            cell.pres * kDerivativePerturbationFactor,
            cell.temp);
        double rsL0 = cell.flui.RS(
            cell.pres * kDerivativePerturbationFactor,
            cell.temp);
        inletSolutionGasPressureDerivative =
            (inletSolutionGasRatio / inletOilVolumeFactor -
             rsL0 / boL0) /
            (cell.pres * 0.001);
    } else {
        ProFlu flutemp = cell.flui;
        flutemp.atualizaPropComp(
            cell.pres * kDerivativePerturbationFactor,
            cell.temp, flutemp.dCalculatedBeta,
            flutemp.oCalculatedLiqComposition,
            flutemp.oCalculatedVapComposition, state.arq.pocinjec);
        double boL0 = flutemp.BOFunc(
            cell.pres * kDerivativePerturbationFactor,
            cell.temp);
        double rsL0 = flutemp.RS(
            cell.pres * kDerivativePerturbationFactor,
            cell.temp);
        inletSolutionGasPressureDerivative =
            (inletSolutionGasRatio / inletOilVolumeFactor -
             rsL0 / boL0) /
            (cell.pres * 0.001);
    }
    ProFlu flutemp = cell.flui;
    return MassTransferFaceState{
        .liquidDensity = inletLiquidDensity,
        .oilVolumeFactor = inletOilVolumeFactor,
        .solutionGasRatio = inletSolutionGasRatio,
        .solutionGasPressureDerivative = inletSolutionGasPressureDerivative};
}

DistributedMassTransferProperties prepareDistributedMassTransferProperties(
    const ThermalState &state, int i, double tmed, ProFlu &leftCellLeftFaceFluid,
    ProFlu &flud) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    const bool useTabulatedPvt =
        state.arq.flashCompleto != 2 || state.arq.miniTabAtraso > 0;
    const bool cellHasNegativeLiquidMassFlowRate = cell.Mliqini < 0;
    const bool leftCellHasNegativeLiquidMassFlowRate = leftCell.Mliqini < 0;
    const MassTransferWaterCuts waterCuts = prepareMassTransferDonors(
        state, i, leftCellHasNegativeLiquidMassFlowRate, leftCellLeftFaceFluid, flud);
    const double fwd = waterCuts.leftFaceWaterCut;
    const double fwe = waterCuts.leftCellLeftFaceWaterCut;
    const double fwC = waterCuts.leftCellWaterCut;

    double rl;
    double rg;

    // compositional case

    rl = flud.MasEspLiq(cell.presaux, tmed);

    rg = flud.MasEspGas(cell.presaux, tmed);

    double betL = leftCell.betL;

    double betI = leftCell.betPigD;
    if (cellHasNegativeLiquidMassFlowRate)
        betI = cell.betPigE;
    if (i > 1)
        betL = state.celula[i - 2].betPigD;
    if (leftCellHasNegativeLiquidMassFlowRate)
        betL = leftCell.betPigE;

    double rhol = (1 - betI) * rl +
                                  betI * cell.fluicol.MasEspFlu(
                                             cell.presaux, tmed);
    double boR;
    double rsR;
    double boR0;
    double rsR0;
    if (useTabulatedPvt) {
        boR = flud.BOFunc(cell.presaux, tmed);
        rsR = flud.RS(cell.presaux, tmed);
        boR0 = flud.BOFunc(cell.presaux * kDerivativePerturbationFactor, tmed);
        rsR0 = flud.RS(cell.presaux * kDerivativePerturbationFactor, tmed);
    } else {
        boR = flud.BOFunc(cell.presaux, tmed);
        rsR = flud.RS(cell.presaux, tmed);
        flud.atualizaPropComp(
            cell.presaux * kDerivativePerturbationFactor, tmed, flud.dCalculatedBeta,
            flud.oCalculatedLiqComposition,
            flud.oCalculatedVapComposition, state.arq.pocinjec);
        boR0 = flud.BOFunc(cell.presaux * kDerivativePerturbationFactor, tmed);
        rsR0 = flud.RS(cell.presaux * kDerivativePerturbationFactor, tmed);
    } // compositional case
    double DRsBoR =
        (rsR / boR - rsR0 / boR0) / (cell.presaux * 0.001);
    double boM;
    double rsM;
    double boM0;
    double rsM0;
    if (useTabulatedPvt) {
        boM = leftCell.flui.BOFunc(
            leftCell.pres, leftCell.temp);
        rsM = leftCell.flui.RS(
            leftCell.pres, leftCell.temp);
        boM0 = leftCell.flui.BOFunc(
            leftCell.pres * kDerivativePerturbationFactor, leftCell.temp);
        rsM0 = leftCell.flui.RS(
            leftCell.pres * kDerivativePerturbationFactor, leftCell.temp);
    } else {
        boM = leftCell.flui.BOFunc(
            leftCell.pres, leftCell.temp);
        rsM = leftCell.flui.RS(
            leftCell.pres, leftCell.temp);
        ProFlu flutemp = leftCell.flui;
        flutemp.atualizaPropComp(
            leftCell.pres * kDerivativePerturbationFactor,
            leftCell.temp, flutemp.dCalculatedBeta,
            flutemp.oCalculatedLiqComposition,
            flutemp.oCalculatedVapComposition, state.arq.pocinjec);
        boM0 = flutemp.BOFunc(
            leftCell.pres * kDerivativePerturbationFactor, leftCell.temp);
        rsM0 = flutemp.RS(
            leftCell.pres * kDerivativePerturbationFactor, leftCell.temp);
    } // compositional case
    double DRsBoM =
        (rsM / boM - rsM0 / boM0) / (leftCell.pres * 0.001);
    double DRsBoMT = 0;
    if (state.arq.cicloAcopTerm == 1) {
        double boM0T;
        double rsM0T;
        if (useTabulatedPvt) {
            boM0T = leftCell.flui.BOFunc(
                leftCell.pres,
                leftCell.temp * kDerivativePerturbationFactor);
            rsM0T = leftCell.flui.RS(
                leftCell.pres,
                leftCell.temp * kDerivativePerturbationFactor);
        } else {
            ProFlu flutemp = leftCell.flui;
            flutemp.atualizaPropComp(
                leftCell.pres,
                leftCell.temp * kDerivativePerturbationFactor,
                flutemp.dCalculatedBeta,
                flutemp.oCalculatedLiqComposition,
                flutemp.oCalculatedVapComposition, state.arq.pocinjec);
            boM0T = flutemp.BOFunc(
                leftCell.pres,
                leftCell.temp * kDerivativePerturbationFactor);
            rsM0T = flutemp.RS(
                leftCell.pres,
                leftCell.temp * kDerivativePerturbationFactor);
        } // compositional case
        DRsBoMT = (rsM / boM - rsM0T / boM0T) /
                                                   (leftCell.temp * 0.001);
    }

    return DistributedMassTransferProperties{
        .fwd = fwd,
        .fwe = fwe,
        .fwC = fwC,
        .rl = rl,
        .rg = rg,
        .betI = betI,
        .betL = betL,
        .rhol = rhol,
        .boR = boR,
        .rsR = rsR,
        .DRsBoR = DRsBoR,
        .boM = boM,
        .rsM = rsM,
        .DRsBoM = DRsBoM,
        .DRsBoMT = DRsBoMT,
    };
}

[[nodiscard]] double lastCellSolutionGasPressureDerivative(const ThermalState &state,
                                                           int i) {
    Cel &cell = state.celula[i];
    double boM;
    double rsM;
    double boM0;
    double rsM0;
    if (state.arq.flashCompleto != 2 ||
        state.arq.miniTabAtraso > 0) {
        boM = cell.flui.BOFunc(
            cell.pres, cell.temp);
        rsM = cell.flui.RS(
            cell.pres, cell.temp);
        boM0 = cell.flui.BOFunc(
            cell.pres * kDerivativePerturbationFactor, cell.temp);
        rsM0 = cell.flui.RS(
            cell.pres * kDerivativePerturbationFactor, cell.temp);
    } else {
        boM = cell.flui.BOFunc(
            cell.pres, cell.temp);
        rsM = cell.flui.RS(
            cell.pres, cell.temp);
        ProFlu flutemp = cell.flui;
        flutemp.atualizaPropComp(
            cell.pres * kDerivativePerturbationFactor, cell.temp,
            flutemp.dCalculatedBeta,
            flutemp.oCalculatedLiqComposition,
            flutemp.oCalculatedVapComposition, state.arq.pocinjec);
        boM0 = flutemp.BOFunc(
            cell.pres * kDerivativePerturbationFactor, cell.temp);
        rsM0 = flutemp.RS(
            cell.pres * kDerivativePerturbationFactor, cell.temp);
    } // compositional case
    double DRsBoM =
        (rsM / boM - rsM0 / boM0) / (cell.pres * 0.001);
    return DRsBoM;
}

DistributedMassTransferCoefficients updateDistributedMassTransferDerivatives(
    const ThermalState &state, int i, double leftCellWaterCut, const ProFlu &leftFaceFluid,
    double leftCellSolutionGasPressureDerivative, double leftCellSolutionGasTemperatureDerivative) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    const bool isLastCell = i == state.ncel;
    double ativa = 1.;
    double limipres = 10;
    if (state.modeloCompleto == 1)
        limipres = 0;
    if (leftCell.pres < limipres ||
        state.TransMassModel != 0)
        ativa = 0.;
    double acop = 1.;
    if (i < 2 || isLastCell)
        acop = 0;

    double A1 = cell.dutoL.area;
    leftCell.ativaDeri = ativa;
    leftCell.DTransDtp =
        ativa * A1 * (1. - leftCell.alf) *
        (1. - leftCell.bet) * (1. - leftCellWaterCut) * leftFaceFluid.Deng *
        kAirDensityAtStandardConditions * leftCellSolutionGasPressureDerivative * (6.29 / 35.31467);
    cell.DTransDtpL = leftCell.DTransDtp;
    if (isLastCell) {
        const double DRsBoM =
            lastCellSolutionGasPressureDerivative(state, i);
        cell.DTransDtp =
            ativa * A1 * (1. - cell.alf) *
            (1. - cell.bet) * (1. - leftCellWaterCut) * leftFaceFluid.Deng *
            kAirDensityAtStandardConditions * DRsBoM * (6.29 / 35.31467);
    }
    if (state.arq.cicloAcopTerm == 1) {
        leftCell.DTransDtT =
            ativa * A1 * (1. - leftCell.alf) *
            (1. - leftCell.bet) * (1. - leftCellWaterCut) * leftFaceFluid.Deng *
            kAirDensityAtStandardConditions * leftCellSolutionGasTemperatureDerivative * (6.29 / 35.31467);
        cell.DTransDtTL = leftCell.DTransDtT;
        if (isLastCell) {

            (void)lastCellSolutionGasPressureDerivative(state, i);
            cell.DTransDtT =
                ativa * A1 * (1. - cell.alf) *
                (1. - cell.bet) * (1. - leftCellWaterCut) * leftFaceFluid.Deng *
                kAirDensityAtStandardConditions * leftCellSolutionGasTemperatureDerivative * (6.29 / 35.31467);
        }
    }

    return DistributedMassTransferCoefficients{
        .ativa = ativa,
        .acop = acop,
        .A1 = A1,
    };
}

void selectDistributedMassTransferModel(
    const ThermalState &state, int i, double ABSjL) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];

    leftCell.TMModel = state.TransMassModel;
    if (state.TransMassModel != 3) {
        if ((((leftCell.alf < 0.001) ||
              (leftCell.alf > kDerivativePerturbationFactor) ||
              (leftCell.bet > kDerivativePerturbationFactor &&
               leftCell.alf < kDerivativePerturbationFactor)) &&
             ABSjL < 0.1) ||
            leftCell.flui.RGO >= (*state.vg1dSP).RGOMax)
            leftCell.TMModel = 3;
        else if (leftCell.estadoPig == 1)
            leftCell.TMModel = 3;
        else if (leftCell.acsr.tipo == kAccessoryLiquidInjection ||
                 leftCell.acsr.tipo == kAccessoryInflowPerformance ||
                 leftCell.acsr.tipo == kAccessoryLeak ||
                 leftCell.acsr.tipo == kAccessoryRadialPorous ||
                 leftCell.acsr.tipo == kAccessoryPorous2D)
            leftCell.TMModel = 3;
        else if (i >= 2) {
            if (state.celula[i - 2].acsr.tipo == kAccessoryChoke &&
                (state.celula[i - 2].acsr.chk.AreaGarg <
                 (1e-3 + state.arq.master1.razareaativ) *
                     state.celula[i - 2].duto.area))
                leftCell.TMModel = 3;
            else if (state.celula[i - 2].acsr.tipo == kAccessoryPump ||
                     state.celula[i - 2].acsr.tipo == 7 ||
                     state.celula[i - 2].acsr.tipo == kAccessoryMultiPump)
                leftCell.TMModel = 0;
        }
        if (state.arq.flashCompleto == 2) {
            double titTeste = leftCell.flui.FracMass(
                leftCell.pres, leftCell.temp);
            if (titTeste > 1.0 - 1e-2 || titTeste < 1e-2)
                leftCell.TMModel = 3;
        }
    }
    if (leftCell.TMModel == 0 &&
        leftCell.alf <= (*state.vg1dSP).CritCond)
        leftCell.TMModel = 1;
    if (leftCell.TMModel == 0 && i == state.ncel)
        leftCell.TMModel = 1;
    if (i == state.ncel)
        cell.FonteMudaFase = 0.;
}

void snapshotMassTransferState(const ThermalState &state, int cellIndex) {
    Cel &cell = state.celula[cellIndex];
    Cel &leftCell = state.celula[cellIndex - 1];
    leftCell.transmassRini = leftCell.transmassR;
    leftCell.FonteMudaFaseini =
        leftCell.FonteMudaFase;
    cell.DTransDxRini = cell.DTransDxR;
    cell.DTransDxLini = cell.DTransDxL;
    cell.DTransDt1ini = cell.DTransDt1;
    cell.DTransDt0ini = cell.DTransDt0;
    cell.DTransDxRpini = cell.DTransDxRp;
    cell.DTransDxLpini = cell.DTransDxLp;
    leftCell.CoefDTLini = leftCell.CoefDTL;
    leftCell.coefTransBetini =
        leftCell.coefTransBet;
    cell.transmassLini = cell.transmassL;
}

void applyDistributedMassTransferModel(
    const ThermalState &state, int i, double leftAbsoluteSuperficialVelocity, const ProFlu &leftCellLeftFaceFluid, const ProFlu &leftFaceFluid,
    const DistributedMassTransferProperties &properties,
    const DistributedMassTransferCoefficients &coefficients, const MassTransferFaceState &previousFace) {
    const double ativa = coefficients.ativa;
    const double A1 = coefficients.A1;
    const double boL = previousFace.oilVolumeFactor;
    const double rsL = previousFace.solutionGasRatio;
    const double fwd = properties.fwd;
    const double fwe = properties.fwe;
    const double fwC = properties.fwC;
    const double betI = properties.betI;
    const double betL = properties.betL;
    const double boR = properties.boR;
    const double rsR = properties.rsR;
    const double boM = properties.boM;
    const double rsM = properties.rsM;
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    selectDistributedMassTransferModel(state, i, leftAbsoluteSuperficialVelocity);

    leftCell.fontedissolv = 0.;

    snapshotMassTransferState(state, i);

    cell.TMModelL = leftCell.TMModel;
    leftCell.FonteMudaFase = 0.;
    if (!(leftCell.TMModel == 0 || leftCell.TMModel == 1))
        return;

    leftCell.transmassR =
        -(cell.QL * (1 - betI) * (leftFaceFluid.rDgD) * leftFaceFluid.Deng *
          kAirDensityAtStandardConditions * (1. - fwd) * rsR * (6.29 / 35.31467) / boR) +
        (leftCell.QL * (1 - betL) * (leftCellLeftFaceFluid.rDgD) *
         leftCellLeftFaceFluid.Deng * kAirDensityAtStandardConditions * (1. - fwe) * rsL * (6.29 / 35.31467) /
         boL);

    leftCell.transmassR /= leftCell.dx;
    leftCell.transmassR += leftCell.fontedissolv;
    cell.transmassL = leftCell.transmassR;
    leftCell.FonteMudaFase =
        leftCell.transmassR -
        leftCell.DTransDtp * leftCell.d2pdt2 -
        leftCell.DTransDtT * leftCell.dTdtIni;
    if (leftCell.TMModel == 1) {
        leftCell.transmassR -=
            ativa * ((1. - leftCell.bet) * (1. - leftCell.alf) * (1. - fwC) * A1 * (leftCell.flui.rDgD) * leftCell.flui.Deng * kAirDensityAtStandardConditions * rsM * (6.29 / 35.31467) / boM) /
            leftCell.dt;
        leftCell.transmassR +=
            ativa * ((1. - leftCell.betini) * (1. - leftCell.alfini) * (1. - fwC) * A1 * (leftCell.flui.rDgD) * leftCell.flui.Deng * kAirDensityAtStandardConditions * rsM * (6.29 / 35.31467) / boM) /
            leftCell.dt;

        cell.transmassL = leftCell.transmassR;
        leftCell.FonteMudaFase =
            leftCell.transmassR;
    }
    if (leftCell.TMModel == 0) {
        leftCell.FonteMudaFase -=
            ativa * ((1. - leftCell.bet) * (1. - leftCell.alf) * (1. - fwC) * A1 * (leftCell.flui.rDgD) * leftCell.flui.Deng * kAirDensityAtStandardConditions * rsM * (6.29 / 35.31467) / boM) /
            leftCell.dt;
        leftCell.FonteMudaFase +=
            ativa * ((1. - leftCell.betini) * (1. - leftCell.alfini) * (1. - fwC) * A1 * (leftCell.flui.rDgD) * leftCell.flui.Deng * kAirDensityAtStandardConditions * rsM * (6.29 / 35.31467) / boM) /
            leftCell.dt;
    }

    if (leftCell.TMModel == 0) {
        updateEquilibriumMassTransferDerivatives(
            state, i, leftCellLeftFaceFluid, leftFaceFluid, properties, coefficients, previousFace);
    } else {
        cell.DTransDxR = 0.;
        cell.DTransDxL = 0.;
        cell.DTransDt1 = 0.;
        cell.DTransDxRp = 0.;
        cell.DTransDxLp = 0.;
        if (state.arq.desligaDeriTransMassDTemp == 1) {
            leftCell.DTransDtT = 0;
            cell.DTransDtTL = 0.;
        }
        leftCell.CoefDTR = 0.;
        leftCell.CoefDTL = 0.;
        leftCell.coefTransBet = 0.;
    }
}

void clearMassTransferDerivatives(const ThermalState &state, int i) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    cell.DTransDxR = 0.;
    cell.DTransDxL = 0.;
    cell.DTransDt1 = 0.;
    cell.DTransDt0 = 0.;
    cell.DTransDxRp = 0.;
    cell.DTransDxLp = 0.;
    leftCell.CoefDTR = 0.;
    leftCell.CoefDTL = 0.;
    leftCell.coefTransBet = 0.;
    if (state.arq.desligaDeriTransMassDTemp == 1) {
        leftCell.DTransDtT = 0;
        cell.DTransDtTL = 0.;
    }
}

[[nodiscard]] UpstreamFaceBasis upstreamFaceBasisOf(const ThermalState &state, int i) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    double gasDensity;
    double flowArea;
    if (cell.QG >= 0) {
        flowArea = cell.dutoL.area;
        gasDensity = leftCell.rgCi;
    } else {
        gasDensity = cell.rgCi;
        flowArea = cell.duto.area;
    }
    return UpstreamFaceBasis{.gasDensity = gasDensity,
                             .amed = flowArea};
}

void setFlowPartitionTerms(const ThermalState &state, int i, double term1,
                           int &branchFlag, int flagValue, bool recordInterfaceFraction) {
    state.celula[i].term1 = term1;
    state.celula[i].term2 = 0.;
    if (recordInterfaceFraction)
        state.celula[i].alfI = term1 == 1. ? 0. : 1.;
    branchFlag = flagValue;
}

void clearDriftClosure(const ThermalState &state, int i) {
    Cel &cell = state.celula[i];
    cell.c0 = 1;
    cell.ud = 0;
    cell.arranjo = 0;
}

void selectAndApplyInteriorFlowRegime(
    const ThermalState &state, const ThermalDependencies &dependencies, int i, Vcr<int> &bif, double ugs,
    double uls, double ugs0, double uls0, double ugs1, double uls1,
    double gasDensity, double rl, double amed, int vexpl) {
    SimulationContext &globals = *state.vg1dSP;
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    Cel &rightCell = state.celula[i + 1];
    const bool noGasSourceOnEitherFace =
        cell.fontemassGL <= globals.localtiny * 1e-5 && cell.fontemassGR <= globals.localtiny * 1e-5;
    const bool noLiquidSourceOnEitherFace =
        (cell.fontemassLL + cell.fontemassCL) <= globals.localtiny * 1e-5 && (cell.fontemassLR + cell.fontemassCR) <= globals.localtiny * 1e-5;
    bif[i] = 1;

    if (leftCell.alfPigD <= globals.localtiny && cell.alfPigE <= globals.localtiny && noGasSourceOnEitherFace) {
        setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
        clearDriftClosure(state, i);
    } else if (leftCell.alfPigD >= (1. - globals.localtiny) && cell.alfPigE >= (1. - globals.localtiny) && (noLiquidSourceOnEitherFace)) {
        setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        clearDriftClosure(state, i);
    } else if (leftCell.acsr.tipo == kAccessoryChoke && leftCell.acsr.chk.AreaGarg <= (1e-3)) {
        setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        clearDriftClosure(state, i);
    }

    else if (ugs >= 0 && leftCell.alfPigD <= globals.localtiny && (noGasSourceOnEitherFace)) {
        setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
        clearDriftClosure(state, i);
        if (fabs(ugs) <= 1e-15 && cell.alfPigE > (1. - globals.localtiny) && uls < 0 && uls0 < 0 && cell.duto.teta > 0) {
            setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        }
        if (fabs(ugs) <= 1e-15 && cell.alfPigE > (1. - 10 * globals.localtiny) && cell.duto.teta < 0) {
            setFlowPartitionTerms(state, i, 0., bif[i], 1, true);
        }
        if (fabs(ugs) <= 1e-15 && cell.alf >= rightCell.alf && ugs1 < 0) {
            bif[i] = 1;
        }
    } else if (ugs <= 0 && cell.alfPigE <= globals.localtiny && (noGasSourceOnEitherFace)) {
        setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
        clearDriftClosure(state, i);
        if (fabs(ugs) <= 1e-15 && leftCell.alfPigD > (1. - globals.localtiny) && uls > 0 && uls1 > 0) {
            setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        }
        if (fabs(ugs) <= 1e-15 && cell.alfL >= leftCell.alfL && ugs0 > 0) {
            bif[i] = 1;
        }
        if (fabs(ugs) <= 1e-15 && fabs(uls) <= 1e-15 && cell.alf < leftCell.alf && cell.duto.teta > 0) {
            bif[i] = 1;
        }
    } else if (uls >= 0 && leftCell.alfPigD >= 1. - 1 * globals.localtiny && (noLiquidSourceOnEitherFace)) {
        setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        clearDriftClosure(state, i);
        if (fabs(uls) <= 1e-15 && cell.alfPigE < globals.localtiny && uls1 < 0) {
            setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
        } else if (fabs(uls1) < globals.localtiny * 1e-5) {
            if (fabs(uls) < globals.localtiny * 1e-5 && cell.alfPigE < globals.localtiny && cell.fontemassGR >= globals.localtiny * 1e-5) {
                setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
            }
            if (fabs(uls) < globals.localtiny * 1e-5 && cell.alfPigE < globals.localtiny && cell.duto.teta >= 0) {
                bif[i] = 1;
            }
            if (fabs(uls) < globals.localtiny * 1e-5 && cell.alfPigE < globals.localtiny && cell.duto.teta < 0) {
                setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
            }
        } else if ((fabs(uls) < 1e-15 && (uls1 < 0 || cell.duto.teta > 0) && ((cell.alfPigE <= (1 - 10 * globals.localtiny + .0 * cell.alfPigER) && cell.alfPigER < 1 - 1 * globals.localtiny) || cell.alfPigE <= 0.7)))
            bif[i] = 1;

    } else if (uls <= 0 && cell.alfPigE >= 1. - globals.localtiny && (noLiquidSourceOnEitherFace)) {
        setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        clearDriftClosure(state, i);
        if (fabs(uls) <= globals.localtiny * 1e-5 && leftCell.alfPigD < globals.localtiny && uls0 > 0) {
            setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
        }

        if (fabs(uls0) < globals.localtiny * 1e-5) {
            if (fabs(uls) < globals.localtiny * 1e-5 && leftCell.alfPigD < globals.localtiny && leftCell.fontemassGR >= globals.localtiny * 1e-5) {
                setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
            }
        } else if ((i > 1 && fabs(uls) < globals.localtiny * 1e-5 && uls0 > 0 && ((leftCell.alfPigD <= 1.0 * state.celula[i - 2].alfPigD && state.celula[i - 2].alfPigD < 0.99) || leftCell.alfPigD < 0.7)) && ugs >= 0.)
            bif[i] = 1;
        else {
            if ((fabs(uls) < globals.localtiny * 1e-5 && uls0 > 0 && ((leftCell.alfPigD <= 1.0 * leftCell.alfL) || leftCell.alfPigD < 0.7)) && ugs >= 0)
                bif[i] = 1;
            else if ((fabs(uls) < globals.localtiny * 1e-5 && cell.duto.teta >= 0.95 * std::numbers::pi / 2. && ((leftCell.alfPigD <= 1.0 * leftCell.alfL) || leftCell.alfPigD < 0.7)) && ugs > 0)
                bif[i] = 1;
        }
    }
    // Keeps liquid from being trapped on an inclined section during slow segregation
    // once the gas velocity reaches zero.
    if ((ugs) <= globals.localtiny * 1e-5 &&
        leftCell.alfPigD >= (1. - globals.localtiny) &&
        cell.alfPigE < (1. - globals.localtiny) && cell.duto.teta > 0.)
        bif[i] = 1;
    if ((ugs) >= -globals.localtiny * 1e-5 &&
        leftCell.alfPigD < (1. - globals.localtiny) &&
        cell.alfPigE >= (1. - globals.localtiny) && leftCell.duto.teta < 0.)
        bif[i] = 1;

    if (bif[i] == 1) {
        applyInteriorDriftPartition(
            state, dependencies, i, ugs, uls, gasDensity, rl, amed, vexpl);
    }
}

void updateInteriorFlowPartitionCell(
    const ThermalState &state, const ThermalDependencies &dependencies, int i, Vcr<int> &bif, Vcr<int> &valv, int explicitMode) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    Cel &rightCell = state.celula[i + 1];
    const bool hasRightCell = i < state.ncel;
    if (hasRightCell) {
        leftCell.alfR = rightCell.alfL = cell.alf;
        leftCell.betR = rightCell.betL = cell.bet;
    } else {
        leftCell.alfR = cell.alf;
        leftCell.betR = cell.bet;
    }
    valv[i] = 1;
    if (leftCell.acsr.tipo == kAccessoryChoke || leftCell.acsr.tipo == kAccessoryVolumetricPump) {
        if ((*cell.acsrL).tipo == kAccessoryChoke && (*cell.acsrL).chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * leftCell.duto.area)
            valv[i] = 0;
        if ((*cell.acsrL).tipo == kAccessoryVolumetricPump && fabs((*cell.acsrL).bvol.freq) > 1)
            valv[i] = 0;
    }
    if (valv[i] != 1) {
        cell.c0 = 1.;
        cell.ud = 0.;
        cell.term1 = 0.;
        cell.term2 = 0.;
        cell.alfI = 1.;
        cell.term1L = leftCell.term1;
        cell.term2L = leftCell.term2;
        leftCell.term1R = cell.term1;
        leftCell.term2R = cell.term2;
        return;
    }

    double betI;
    double rl;
    if (cell.QL < 0.) {
        betI = cell.betPigE;
        rl = (1 - betI) * cell.rpCi + betI * cell.rcCi;
    } else {
        betI = leftCell.betPigD;
        rl = (1 - betI) * leftCell.rpCi + betI * leftCell.rcCi;
    }
    const UpstreamFaceBasis upstream = upstreamFaceBasisOf(state, i);
    const double gasDensity = upstream.gasDensity;
    const double amed = upstream.amed;
    double ugs = cell.QG / (amed);
    double uls = cell.QL / (amed);

    double amedL = cell.dutoL.area;
    double betIL;
    if (i < 2)
        betIL = leftCell.betL;
    else
        betIL = state.celula[i - 2].betPigD;
    if (leftCell.QL < 0.)
        betIL = leftCell.betPigE;
    double rgL = cell.rgLi;
    double rlL = (1 - betIL) * cell.rpLi + betIL * cell.rcLi;
    double ugs0 = (cell.ML - cell.MliqiniL) / (rgL * amedL);
    double uls0 = (cell.MliqiniL) / (rlL * amedL);

    double amedR = cell.dutoR.area;
    double betIR = cell.betPigD;
    if (cell.QLR < 0.) {
        if (i > state.ncel - 2)
            betIR = cell.betR;
        else
            betIR = rightCell.betPigE;
    }
    double rgR = cell.rgRi;
    double rlR = (1 - betIR) * cell.rpRi + betIR * cell.rcRi;
    double ugs1 = (cell.MR - cell.MliqiniR) / (rgR * amedR);
    double uls1 = (cell.MliqiniR) / (rlR * amedR);

    selectAndApplyInteriorFlowRegime(
        state, dependencies, i, bif, ugs, uls, ugs0, uls0, ugs1, uls1,
        gasDensity, rl, amed, explicitMode);
}

void updateOutletBoundaryFlowPartition(
    const ThermalState &state, const ThermalDependencies &dependencies, int i, Vcr<int> &bif, int explicitMode) {
    SimulationContext &globals = *state.vg1dSP;
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    const bool noLiquidSourceOnEitherFace =
        (cell.fontemassLL + cell.fontemassCL) <= globals.localtiny * 1e-5 && (cell.fontemassLR + cell.fontemassCR) <= globals.localtiny * 1e-5;
    state.celula[state.ncel - 1].alfR = state.celula[state.ncel].alf;
    state.celula[state.ncel].alfR = state.celula[state.ncel].alf;
    state.celula[state.ncel - 1].betR = state.celula[state.ncel].bet;
    state.celula[state.ncel].betR = state.celula[state.ncel].bet;

    double razdx = cell.dxL / (cell.dx + cell.dxL);
    double pmed = cell.presaux;
    double tmed = cell.temp * razdx + leftCell.temp * (1. - razdx);
    double betI = cell.betL;
    if (cell.QL < 0.)
        betI = cell.bet;
    double rg = cell.flui.MasEspGas(pmed, tmed);
    double rl = (1 - betI) * cell.flui.MasEspLiq(pmed, tmed) + betI * cell.fluicol.MasEspFlu(pmed, tmed);
    double amed = cell.duto.area;
    if (cell.MC >= 0)
        amed = cell.dutoL.area;
    double ugs = cell.QG / (amed);
    double uls = cell.QL / (amed);

    double amedL = cell.dutoL.area;
    double razdxL = leftCell.dxL / (leftCell.dx + leftCell.dxL);
    double pmedL = leftCell.presaux;
    double tmedL = leftCell.temp * razdxL + leftCell.tempL * (1. - razdxL);
    double betIL = leftCell.betL;
    if (leftCell.QL < 0.)
        betIL = leftCell.bet;
    double rlL = (1 - betIL) * cell.flui.MasEspLiq(pmedL, tmedL) + betIL * cell.fluicol.MasEspFlu(pmedL, tmedL);
    double uls0 = (cell.MliqiniL) / (rlL * amedL);

    double amedR = cell.dutoR.area;
    double razdxR = cell.dxR / (cell.dxR + cell.dx);
    double pmedR = cell.pres;
    double tmedR = cell.temp * razdxR + cell.tempR * (1. - razdxR);
    double betIR = cell.bet;
    double rlR = (1 - betIR) * cell.flui.MasEspLiq(pmedR, tmedR) + betIR * cell.fluicol.MasEspFlu(pmedR, tmedR);
    double uls1 = (cell.MliqiniR) / (rlR * amedR);

    bif[i] = 1;

    if (cell.alfL <= globals.localtiny && cell.alf <= globals.localtiny && cell.fontemassGL <= 0 && cell.fontemassGR <= 0) {
        setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
        cell.c0 = 1. - globals.localtiny;
        cell.ud = 0.;
        cell.arranjo = 0;
    } else if (cell.alfL >= (1. - globals.localtiny) && cell.alf >= (1. - globals.localtiny) && cell.fontemassLL <= 0 && cell.fontemassLR <= 0) {
        setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        cell.c0 = 1. - globals.localtiny;
        cell.ud = 0.;
        cell.arranjo = 0;
    } else if (ugs > 0 && cell.alfL <= globals.localtiny && (cell.fontemassGL <= 0. && cell.fontemassGR <= 0.)) {
        setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
        cell.c0 = 1. - globals.localtiny;
        cell.ud = 0.;
        cell.arranjo = 0;
        if (fabs(ugs) <= 1e-15 && cell.alf > (1. - globals.localtiny) && uls < 0 && uls0 < 0) {
            setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        }
    } else if (ugs < 0 && cell.alf <= globals.localtiny && (cell.fontemassGL <= 0. && cell.fontemassGR <= 0.)) {
        setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
        cell.c0 = 1. - globals.localtiny;
        cell.ud = 0.;
        cell.arranjo = 0;
        if (fabs(ugs) <= 1e-15 && cell.alfL > (1. - globals.localtiny) && uls > 0 && uls1 > 0) {
            setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        }
    } else if (uls >= 0 && leftCell.alf >= 1. - globals.localtiny && (noLiquidSourceOnEitherFace)) {
        setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        clearDriftClosure(state, i);
        if (fabs(uls) <= 1e-15 && cell.alf < globals.localtiny && uls1 < 0) {
            setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
        } else if (fabs(uls1) < globals.localtiny * 1e-5) {
            if (fabs(uls) < globals.localtiny * 1e-5 && cell.alf < globals.localtiny && cell.fontemassGR >= globals.localtiny * 1e-5) {
                setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
            }
        } else if (fabs(uls) < 1e-15 && uls1 < 0 && cell.alf <= (1 - 1 * globals.localtiny))
            bif[i] = 1;
    }

    else if (uls <= 0 && cell.alf >= 1. - globals.localtiny && (noLiquidSourceOnEitherFace)) {
        setFlowPartitionTerms(state, i, 0., bif[i], 0, true);
        clearDriftClosure(state, i);
        if (fabs(uls) <= globals.localtiny * 1e-5 && leftCell.alf < globals.localtiny && uls0 > 0) {
            setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
        }
        if (fabs(uls0) < globals.localtiny * 1e-5) {
            if (fabs(uls) < globals.localtiny * 1e-5 && leftCell.alf < globals.localtiny && leftCell.fontemassGR >= globals.localtiny * 1e-5) {
                setFlowPartitionTerms(state, i, 1., bif[i], 0, true);
            }
        } else if (fabs(uls) < globals.localtiny * 1e-5 && uls0 > 0 && ((leftCell.alfPigD <= 1.0 * state.celula[i - 2].alfPigD && state.celula[i - 2].alfPigD < 0.99) || leftCell.alfPigD < 0.7))
            bif[i] = 1;
        else if (fabs(uls) < globals.localtiny * 1e-5 && uls0 > 0 && ((leftCell.alfPigD <= 1.0 * leftCell.alfL) || leftCell.alfPigD < 0.7))
            bif[i] = 1;
    }

    if (bif[i] == 1) {
        const double alfmed = cell.alfL;
        cell.alfI = alfmed;
        double c0;
        double ud;
        if (explicitMode == 0)
            driftflux::coefficient::instantaneous(dependencies.closure, i, c0, ud);
        else {
            c0 = 1.;
            ud = 0.;
        }
        if (state.arq.escorregamentoCelulaContorno == 0) {
            c0 = 1.;
            ud = 0.;
        }
        cell.c0 = c0;
        cell.ud = ud;
        double num = (1. - alfmed * c0);
        double den = 1. + alfmed * (rg / rl) * c0 - alfmed * c0;
        if (fabs(den) > 1e-15) {
            cell.term1 = num / den;
            cell.term2 = (-amed * alfmed * rg * ud) / den;
        } else {
            cell.term1 = alfmed < 0.5 ? 1. : 0.;
            cell.term2 = 0.;
        }
    }

    cell.term1L = leftCell.term1;
    cell.term2L = leftCell.term2;
    leftCell.term1R = cell.term1;
    leftCell.term2R = cell.term2;
}

void blendNeighbourDriftClosure(const ThermalState &state, int i,
                                int neighbourIndex, int blendIndex,
                                const Vcr<int> &bif,
                                Vcr<double> &c0V, Vcr<double> &udV) {
    double ang;
    double angL;
    ang = state.celula[i].duto.teta;
    angL = state.celula[neighbourIndex].duto.teta;
    if (((ang != angL) && bif[blendIndex] != 0) ||
        (state.celula[i].arranjo != state.celula[blendIndex].arranjo && bif[blendIndex] != 0)) {
        c0V[i] = (state.celula[i].dx * state.celula[i].c0 + state.celula[neighbourIndex].dx * state.celula[neighbourIndex].c0) / (state.celula[i].dx + state.celula[neighbourIndex].dx);
        if (ang * angL >= 0)
            udV[i] = (state.celula[i].dx * state.celula[i].ud + state.celula[neighbourIndex].dx * state.celula[neighbourIndex].ud) / (state.celula[i].dx + state.celula[neighbourIndex].dx);
    }
}

void finalizeFlowPartitionTerms(
    const ThermalState &state, const Vcr<int> &bif, const Vcr<int> &valv) {
    int parada = 0;
    for (int cellIndex = 1; cellIndex < state.ncel; cellIndex++) {
        Cel &cell = state.celula[cellIndex];
        if (cell.acsr.tipo == kAccessoryChoke && cell.acsr.chk.AreaGarg <= 1e-15 * cell.acsr.chk.AreaTub)
            parada = 1;
        else if (state.chokeSup.AreaGarg <= 1.e-15 * state.chokeSup.AreaTub)
            parada = 1;
    }

    Vcr<double> c0V(state.ncel, 0.);
    Vcr<double> udV(state.ncel, 0.);
    for (int i = 1; i < state.ncel; i++) {
        Cel &cell = state.celula[i];
        c0V[i] = cell.c0;
        udV[i] = cell.ud;
        if (bif[i] == 1 && valv[i] == 1 && i > 2) {
            int iViz = i - 1;
            int iViz2 = i - 2;
            if (cell.QG < 0) {
                iViz = i + 1;
                iViz2 = i;
            }
            if ((state.celula[iViz].acsr.tipo == kAccessoryNone && (state.celula[iViz2].acsr.tipo != kAccessoryChoke || state.celula[iViz2].acsr.chk.AreaGarg > (1e-3))) &&
                (cell.arranjo != state.celula[iViz].arranjo && bif[iViz] != 0)) {
                c0V[i] = (cell.dx * cell.c0 + state.celula[iViz].dx * state.celula[iViz].c0) / (cell.dx + state.celula[iViz].dx);
                if (cell.duto.teta * state.celula[iViz].duto.teta >= 0)
                    udV[i] = (cell.dx * cell.ud + state.celula[iViz].dx * state.celula[iViz].ud) / (cell.dx + state.celula[iViz].dx);
            } else if (i > 2) {
                if ((state.celula[i - 1].acsr.tipo == kAccessoryNone && (state.celula[i - 2].acsr.tipo != kAccessoryChoke || state.celula[i - 2].acsr.chk.AreaGarg > (1e-3))) &&
                    cell.QG >= 0) {
                    blendNeighbourDriftClosure(state, i, i - 1,
                                               iViz, bif, c0V, udV);
                } else if ((state.celula[i + 1].acsr.tipo == kAccessoryNone && (cell.acsr.tipo != kAccessoryChoke || cell.acsr.chk.AreaGarg > (1e-3))) &&
                           cell.QG < 0) {
                    blendNeighbourDriftClosure(state, i, i + 1,
                                               iViz, bif, c0V, udV);
                }
            }
        }
    }

    for (int cellIndex = 1; cellIndex < state.ncel; cellIndex++) {
        finalizeFlowPartitionCell(state, cellIndex, parada, bif, valv);
    }
    for (int cellIndex = 1; cellIndex <= state.ncel; cellIndex++) {
        Cel &cell = state.celula[cellIndex];
        Cel &leftCell = state.celula[cellIndex - 1];
        cell.term1L = leftCell.term1;
        cell.term2L = leftCell.term2;
        leftCell.term1R = cell.term1;
        leftCell.term2R = cell.term2;
        leftCell.alfRI = cell.alfI;
        leftCell.c0R = cell.c0;
        leftCell.udR = cell.ud;
    }

    state.celula[state.ncel].alfRI = state.celula[state.ncel].alfI;
    state.celula[state.ncel].c0R = state.celula[state.ncel].c0;
    state.celula[state.ncel].udR = state.celula[state.ncel].ud;
}

void applyNoSlipClosure(const ThermalState &state, int i, double term1,
                        int &branchFlag, double xc0,
                        double xud, bool recordInterfaceFraction) {
    Cel &cell = state.celula[i];
    cell.term1 = term1;
    cell.term2 = 0.;
    if (recordInterfaceFraction)
        cell.alfI = term1 == 1. ? 0. : 1.;
    branchFlag = 0;
    cell.c0 = 1 + 0 * xc0;
    cell.ud = 0 * xud;
    cell.arranjo = 0;
}

inline void InletBoundaryRegime::applyInletOverrides(const ThermalState &state, int i,
                                                     int &branchFlag, double superficialGasVelocity,
                                                     double superficialLiquidVelocity) {
    SimulationContext &globals = *state.vg1dSP;
    if (superficialLiquidVelocity >= 0 && state.alfE > 1 - globals.localtiny) {
        setFlowPartitionTerms(state, i, 0., branchFlag, 0, true);
    }
    if (superficialGasVelocity >= 0 && state.alfE < globals.localtiny) {
        setFlowPartitionTerms(state, i, 1., branchFlag, 0, true);
    }
}

inline void InletBoundaryRegime::updateClosure(const ThermalState &state, const ThermalDependencies &dependencies, int cellIndex, double &c0,
                                               double &ud) {
    driftflux::coefficient::initialization(dependencies.closure, cellIndex, c0, ud);
    state.celula[cellIndex].c0 = c0;
    state.celula[cellIndex].ud = ud;
}

inline void BufferedInletRegime::applyInletOverrides(const ThermalState &, int, int &, double, double) {}

inline void BufferedInletRegime::updateClosure(const ThermalState &state, const ThermalDependencies &dependencies, int cellIndex, double &c0,
                                               double &ud) {
    driftflux::coefficient::bufferedInitialization(dependencies.closure, cellIndex, c0, ud);
}

template <typename Regime>
void selectAndApplyInletRegime(
    const ThermalState &state, const ThermalDependencies &dependencies, int cellIndex, int &bif, double xc0,
    double xud, double ugs, double uls, double uls1, double gasDensity, double rl, double amed, int explicitMode) {
    SimulationContext &globals = *state.vg1dSP;
    Cel &cell = state.celula[cellIndex];
    const bool noGasSourceOnEitherFace =
        cell.fontemassGL <= globals.localtiny * 1e-5 && cell.fontemassGR <= globals.localtiny * 1e-5;
    const bool noLiquidSourceOnEitherFace =
        (cell.fontemassLL + cell.fontemassCL) <= globals.localtiny * 1e-5 && (cell.fontemassLR + cell.fontemassCR) <= globals.localtiny * 1e-5;
    bif = 1;

    if (state.alfE < globals.localtiny && cell.alfPigE <= globals.localtiny && noGasSourceOnEitherFace) {
        applyNoSlipClosure(state, cellIndex, 1., bif, xc0,
                           xud, Regime::recordsInterfaceFraction);
    } else if (state.alfE >= (1. - globals.localtiny) && cell.alfPigE >= (1. - globals.localtiny) && (noLiquidSourceOnEitherFace)) {
        applyNoSlipClosure(state, cellIndex, 0., bif, xc0,
                           xud, Regime::recordsInterfaceFraction);
    } else if (ugs >= 0 && state.alfE <= globals.localtiny && (noGasSourceOnEitherFace)) {
        applyNoSlipClosure(state, cellIndex, 1., bif, xc0,
                           xud, Regime::recordsInterfaceFraction);
        if (fabs(ugs) <= 1e-15 && cell.alfPigE > (1. - globals.localtiny) && uls < 0 && cell.duto.teta > 0) {
            setFlowPartitionTerms(state, cellIndex, 0., bif, 0, Regime::recordsInterfaceFraction);
        }
        if (fabs(ugs) <= 1e-15 && cell.alfPigE > (1. - 1 * globals.localtiny) && cell.duto.teta < 0 && uls > 0) {
            setFlowPartitionTerms(state, cellIndex, 0., bif, 1, Regime::recordsInterfaceFraction);
        }
        if (fabs(ugs) <= 1e-15 && cell.alf >= state.alfE && uls < 0) {
            bif = 1;
        }
    } else if (ugs <= 0 && cell.alfPigE <= globals.localtiny && (noGasSourceOnEitherFace)) {
        applyNoSlipClosure(state, cellIndex, 1., bif, xc0,
                           xud, Regime::recordsInterfaceFraction);
        if (fabs(ugs) <= 1e-15 && state.alfE > (1. - globals.localtiny) && uls > 0) {
            setFlowPartitionTerms(state, cellIndex, 0., bif, 0, Regime::recordsInterfaceFraction);
        }
        if (fabs(ugs) <= 1e-15 && state.alfE > globals.localtiny && uls > 0) {
            bif = 1;
        }
    } else if (uls >= 0 && state.alfE >= 1. - globals.localtiny && (noLiquidSourceOnEitherFace)) {
        applyNoSlipClosure(state, cellIndex, 0., bif, xc0,
                           xud, Regime::recordsInterfaceFraction);
        if (fabs(uls) <= 1e-15 && cell.alfPigE < globals.localtiny && uls1 < 0) {
            setFlowPartitionTerms(state, cellIndex, 1., bif, 0, Regime::recordsInterfaceFraction);
        } else if (fabs(uls1) < globals.localtiny * 1e-5) {
            if (fabs(uls) < globals.localtiny * 1e-5 && cell.alfPigE < globals.localtiny && cell.fontemassGR >= globals.localtiny * 1e-5) {
                setFlowPartitionTerms(state, cellIndex, 1., bif, 0, Regime::recordsInterfaceFraction);
            }
        } else if (fabs(uls) < 1e-15 && uls1 < 0 && ((cell.alfPigE <= (1 - 1 * globals.localtiny + .0 * cell.alfPigER) && cell.alfPigER < 1 - 1 * globals.localtiny) || cell.alfPigE <= 0.7))
            bif = 1;

    } else if (uls <= 0 && cell.alfPigE >= 1. - globals.localtiny && (noLiquidSourceOnEitherFace)) {
        applyNoSlipClosure(state, cellIndex, 0., bif, xc0,
                           xud, Regime::recordsInterfaceFraction);
        if (fabs(uls) <= globals.localtiny * 1e-5 && state.alfE < globals.localtiny && uls1 < 0) {
            setFlowPartitionTerms(state, cellIndex, 1., bif, 0, Regime::recordsInterfaceFraction);
        }

        if (fabs(uls1) < globals.localtiny * 1e-5) {
            if (fabs(uls) < globals.localtiny * 1e-5 && state.alfE < globals.localtiny) {
                setFlowPartitionTerms(state, cellIndex, 1., bif, 0, Regime::recordsInterfaceFraction);
            }
        } else if (fabs(uls) < globals.localtiny * 1e-5 && ugs < 0 && (state.alfE < 0.7))
            bif = 1;
    }
    if (uls > 0 && fabs(ugs) <= globals.localtiny * 1e-5 && state.alfE > globals.localtiny && state.alfE < 1 - globals.localtiny)
        bif = 1;
    if (ugs > 0 && fabs(uls) <= globals.localtiny * 1e-5 && state.alfE > globals.localtiny && state.alfE < 1 - globals.localtiny)
        bif = 1;
    Regime::applyInletOverrides(state, cellIndex, bif,
                                ugs, uls);

    if (bif == 1) {

        double c0;
        double ud;
        const double alfmed = ugs < 0 ? cell.alfPigE : state.alfE;
        if constexpr (Regime::recordsInterfaceFraction)
            cell.alfI = cell.alfPigE;
        if (explicitMode == 0)
            Regime::updateClosure(state, dependencies, cellIndex, c0, ud);
        else {
            c0 = 1.;
            ud = 0.;
            cell.c0 = c0;
            cell.ud = ud;
        }
        double num = (1. - alfmed * c0);
        double den = 1 + c0 * alfmed * ((gasDensity / rl) - 1.);
        if (fabs(den) > 1e-15) {
            cell.term1 = num / den;
            cell.term2 = (-amed * alfmed * gasDensity * ud) / den;
        } else {
            cell.term1 = alfmed < 0.5 ? 1. : 0.;
            cell.term2 = 0.;
        }
    }
}

void selectAndApplyInletBoundaryFlowRegime(
    const ThermalState &state, const ThermalDependencies &dependencies, int i, Vcr<int> &bif, double distributionCoefficient,
    double driftVelocity, double superficialGasVelocity, double superficialLiquidVelocity, double rightSuperficialLiquidVelocity, double gasDensity, double liquidDensity, double area, int explicitMode) {
    selectAndApplyInletRegime<InletBoundaryRegime>(
        state, dependencies, i, bif[i], distributionCoefficient, driftVelocity,
        superficialGasVelocity, superficialLiquidVelocity, rightSuperficialLiquidVelocity,
        gasDensity, liquidDensity, area, explicitMode);
}

void selectAndApplyBufferedOutletFlowRegime(
    const ThermalState &state, const ThermalDependencies &dependencies, int i, double xc0, double driftVelocity,
    double ugs, double uls, double ugs0, double uls0, double ugs1,
    double uls1, double rg, double rl,
    double amed) {
    SimulationContext &globals = *state.vg1dSP;
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    Cel &rightCell = state.celula[i + 1];
    const bool noGasSourceOnEitherFace =
        cell.fontemassGL <= globals.localtiny * 1e-5 && cell.fontemassGR <= globals.localtiny * 1e-5;
    const bool noLiquidSourceOnEitherFace =
        (cell.fontemassLL + cell.fontemassCL) <= globals.localtiny * 1e-5 && (cell.fontemassLR + cell.fontemassCR) <= globals.localtiny * 1e-5;
    int bif = 1;

    if (leftCell.alfPigD <= globals.localtiny && cell.alfPigE <= globals.localtiny && noGasSourceOnEitherFace) {
        applyNoSlipClosure(state, i, 1., bif, xc0,
                           driftVelocity);
    } else if (leftCell.alfPigD >= (1. - globals.localtiny) && cell.alfPigE >= (1. - globals.localtiny) && (noLiquidSourceOnEitherFace)) {
        applyNoSlipClosure(state, i, 0., bif, xc0,
                           driftVelocity);
    } else if (leftCell.acsr.tipo == kAccessoryChoke && leftCell.acsr.chk.AreaGarg <= (1e-3)) {
        applyNoSlipClosure(state, i, 0., bif, xc0,
                           driftVelocity);
    }

    else if (ugs >= 0 && leftCell.alfPigD <= globals.localtiny && (noGasSourceOnEitherFace)) {
        applyNoSlipClosure(state, i, 1., bif, xc0,
                           driftVelocity);
        if (fabs(ugs) <= 1e-15 && cell.alfPigE > (1. - globals.localtiny) && uls < 0 && uls0 < 0 && cell.duto.teta > 0) {
            setFlowPartitionTerms(state, i, 0., bif, 0);
        }
        if (fabs(ugs) <= 1e-15 && cell.alfPigE > (1. - 10 * globals.localtiny) && cell.duto.teta < 0) {
            setFlowPartitionTerms(state, i, 0., bif, 1);
        }
        if (fabs(ugs) <= 1e-15 && cell.alf >= rightCell.alf && ugs1 < 0) {
            bif = 1;
        }
    } else if (ugs <= 0 && cell.alfPigE <= globals.localtiny && (noGasSourceOnEitherFace)) {
        applyNoSlipClosure(state, i, 1., bif, xc0,
                           driftVelocity);
        if (fabs(ugs) <= 1e-15 && leftCell.alfPigD > (1. - globals.localtiny) && uls > 0 && uls1 > 0) {
            setFlowPartitionTerms(state, i, 0., bif, 0);
        }
        if (fabs(ugs) <= 1e-15 && cell.alfL >= leftCell.alfL && ugs0 > 0) {
            bif = 1;
        }
    } else if (uls >= 0 && leftCell.alfPigD >= 1. - globals.localtiny && (noLiquidSourceOnEitherFace)) {
        applyNoSlipClosure(state, i, 0., bif, xc0,
                           driftVelocity);
        if (fabs(uls) <= 1e-15 && cell.alfPigE < globals.localtiny && uls1 < 0) {
            setFlowPartitionTerms(state, i, 1., bif, 0);
        } else if (fabs(uls1) < globals.localtiny * 1e-5) {
            if (fabs(uls) < globals.localtiny * 1e-5 && cell.alfPigE < globals.localtiny && cell.fontemassGR >= globals.localtiny * 1e-5) {
                setFlowPartitionTerms(state, i, 1., bif, 0);
            }
        } else if (fabs(uls) < 1e-15 && uls1 < 0 && ((cell.alfPigE <= (1 - 1 * globals.localtiny + .0 * cell.alfPigER) && cell.alfPigER < 1 - 1 * globals.localtiny) || cell.alfPigE <= 0.7))
            bif = 1;

    } else if (uls <= 0 && cell.alfPigE >= 1. - globals.localtiny && (noLiquidSourceOnEitherFace)) {
        applyNoSlipClosure(state, i, 0., bif, xc0,
                           driftVelocity);
        if (fabs(uls) <= globals.localtiny * 1e-5 && leftCell.alfPigD < globals.localtiny && uls0 > 0) {
            setFlowPartitionTerms(state, i, 1., bif, 0);
        }

        if (fabs(uls0) < globals.localtiny * 1e-5) {
            if (fabs(uls) < globals.localtiny * 1e-5 && leftCell.alfPigD < globals.localtiny && leftCell.fontemassGR >= globals.localtiny * 1e-5) {
                setFlowPartitionTerms(state, i, 1., bif, 0);
            }
        } else if (i > 1 && fabs(uls) < globals.localtiny * 1e-5 && uls0 > 0 && ((leftCell.alfPigD <= 1.0 * state.celula[i - 2].alfPigD && state.celula[i - 2].alfPigD < 0.99) || leftCell.alfPigD < 0.7))
            bif = 1;
        else if (fabs(uls) < globals.localtiny * 1e-5 && uls0 > 0 && ((leftCell.alfPigD <= 1.0 * leftCell.alfL) || leftCell.alfPigD < 0.7))
            bif = 1;
    }

    if (ugs < 0 && cell.alf > globals.localtiny && cell.alf < 1. - globals.localtiny)
        bif = 1;

    if (bif == 1) {

        double c0;
        double ud;
        const double alfmed = ugs < 0 ? cell.alfPigE : leftCell.alfPigD;
        driftflux::coefficient::buffered(dependencies.closure, i, c0, ud);
        if (state.arq.escorregamentoCelulaContorno == 0) {
            c0 = 1.;
            ud = 0.;
        }
        double num = (1. - alfmed * c0);
        double den = 1 + c0 * alfmed * ((rg / rl) - 1.);
        if (fabs(den) > 1e-15) {
            cell.term1 = num / den;
            cell.term2 = (-amed * alfmed * rg * ud) / den;
        } else {
            cell.term1 = alfmed < 0.5 ? 1. : 0.;
            cell.term2 = 0.;
        }
        if (leftCell.acsr.tipo == kAccessoryChoke && leftCell.acsr.chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * leftCell.duto.area) {
            cell.term1 = 0.;
            cell.term2 = 0.;
        }
    }
}

void selectAndApplyBufferedInletFlowRegime(
    const ThermalState &state, const ThermalDependencies &dependencies, int i, double distributionCoefficient, double driftVelocity,
    double superficialGasVelocity, double superficialLiquidVelocity, double rightSuperficialLiquidVelocity, double gasDensity, double rholp, double flowArea) {
    int branchFlag = 1;
    selectAndApplyInletRegime<BufferedInletRegime>(
        state, dependencies, i, branchFlag, distributionCoefficient, driftVelocity,
        superficialGasVelocity, superficialLiquidVelocity, rightSuperficialLiquidVelocity,
        gasDensity, rholp, flowArea);
}

void refreshTemperatureCell(const ThermalState &state, int i) {
    computeCellTemperature(state, i, 0);
    Cel &cell = state.celula[i];
    cell.dTdt = (cell.temp - cell.tempini) / state.dt;
    cell.dTdtIni = cell.dTdt;
}

void refreshPoissonTemperatures(const ThermalState &state) {
    if (state.poisson2DCellCount <= 1)
        return;
    CapturaExcecao capturaOmp;
#pragma omp parallel for num_threads((*state.vg1dSP).ntrd)
    for (int index = 0; index < state.poisson2DCellCount; ++index) {
        try {
            refreshTemperatureCell(state, state.indCelPoisson2D[index]);
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();
}

void refreshRegularTemperatures(const ThermalState &state) {
    CapturaExcecao capturaOmp;
#pragma omp parallel for num_threads((*state.vg1dSP).ntrd)
    for (int index = 0; index <= state.ncel; ++index) {
        try {
            if (state.celula[index].calor.difus2D == 0)
                refreshTemperatureCell(state, index);
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();
}

void refreshTemperatureField(const ThermalState &state) {
    refreshPoissonTemperatures(state);
    refreshRegularTemperatures(state);
}

TemperatureSourceTerms computeSteadySourceTerms(const ThermalState &state,
                                                int i,
                                                double pmed,
                                                double tmed,
                                                double dx) {
    Cel &leftCell = state.celula[i - 1];
    double tfonte = leftCell.temp;
    double cpgF;
    double razcpF;
    double cplF;

    if (leftCell.acsr.tipo == kAccessoryGasInjection) {
        tfonte = leftCell.acsr.injg.temp;
        cpgF = leftCell.acsr.injg.FluidoPro.CalorGas(pmed, tfonte);
        razcpF = leftCell.acsr.injg.FluidoPro.ConstAdG(pmed, tfonte);
        cplF = 0.;
    } else if (leftCell.acsr.tipo == kAccessoryLiquidInjection) {
        tfonte = leftCell.acsr.injl.temp;
        cpgF = 0.;
        razcpF = 1.;
        cplF = (1. - leftCell.acsr.injl.bet) * leftCell.acsr.injl.FluidoPro.CalorLiq(pmed, tmed) + leftCell.acsr.injl.bet * leftCell.acsr.injl.fluidocol.CalorLiq(pmed, tmed);
    } else if (leftCell.acsr.tipo == kAccessoryInflowPerformance) {
        tfonte = leftCell.acsr.ipr.Tres;
        cpgF = leftCell.acsr.ipr.FluidoPro.CalorGas(pmed, tmed);
        razcpF = leftCell.acsr.ipr.FluidoPro.ConstAdG(pmed, tmed);
        cplF = leftCell.acsr.ipr.FluidoPro.CalorLiq(pmed, tmed);
    } else if (leftCell.acsr.tipo == kAccessoryLeak && leftCell.acsr.fontechk.abertura > 1e-6 &&
               (leftCell.fontemassCR + leftCell.fontemassGR + leftCell.fontemassLR) > 1e-9) {
        tfonte = leftCell.acsr.fontechk.tamb;
        cpgF = leftCell.acsr.fontechk.fluidoPamb.CalorGas(pmed, tmed);
        razcpF = leftCell.acsr.fontechk.fluidoPamb.ConstAdG(pmed, tmed);
        cplF = (1. - leftCell.acsr.fontechk.betISamb) *
                                       leftCell.acsr.fontechk.fluidoPamb.CalorLiq(pmed, tmed) +
                                   leftCell.acsr.fontechk.betISamb * leftCell.acsr.fontechk.fluidocol.CalorLiq(pmed, tmed);
    } else if (leftCell.acsr.tipo == kAccessoryRadialPorous) {
        tfonte = leftCell.acsr.radialPoro.tRes;
        cpgF = leftCell.acsr.radialPoro.flup.CalorGas(pmed, tmed);
        razcpF = leftCell.acsr.radialPoro.flup.ConstAdG(pmed, tmed);
        cplF = leftCell.acsr.radialPoro.flup.CalorLiq(pmed, tmed);
    } else if (leftCell.acsr.tipo == kAccessoryPorous2D) {
        tfonte = leftCell.acsr.poroso2D.dados.tRes;
        cpgF = leftCell.acsr.poroso2D.dados.flup.CalorGas(pmed, tmed);
        razcpF = leftCell.acsr.poroso2D.dados.flup.ConstAdG(pmed, tmed);
        cplF = leftCell.acsr.poroso2D.dados.flup.CalorLiq(pmed, tmed);
    } else {
        clearSourceSpecificHeats(cpgF, razcpF,
                                 cplF);
    }

    double fontemassL = 0;
    if (leftCell.fontemassLR > 0.)
        fontemassL = leftCell.fontemassLR / dx;
    if (leftCell.fontemassCR > 0.)
        fontemassL += leftCell.fontemassCR / dx;
    fontemassL *= (cplF) * (tfonte - leftCell.temp);

    double fontemassG = leftCell.fontemassGR / dx;
    if (fontemassG > 0.)
        fontemassG *= (cpgF) * (tfonte - leftCell.temp);
    else
        fontemassG = 0;
    return TemperatureSourceTerms{.fontemassG = fontemassG,
                                  .fontemassL = fontemassL};
}

double applySteadyAnnulusCoupling(const ThermalState &state, int i,
                                  double pmedi,
                                  double tmedi,
                                  double cpg,
                                  double rhog) {
    Cel &leftCell = state.celula[i - 1];
    double annulusResistance = 0.;
    // checks whether there is coupling with the annulus:
    if (state.arq.lingas == 1 && (i - 1 <= state.ColunaAnulaIni && i - 1 >= state.ColunaAnulaFim)) {
        int j = state.ColunaAnulaIni + state.AnulaColunaIni - (i - 1);
        // with coupling:

        if (state.iterperm == 0 && (i - 1) < state.ColunaAnulaIni) {
            // on the first iteration, the resistance of casing + cement +
            // formation is considered; on the other iterations
            // it is enough to determine the heat exchange between the tubing and the annulus gas
            // in the coupled model, the tubing has no casing+cement+formation wall definition;
            // to obtain this resistance, the heat-exchange model of the
            // annulus has to be used, which is done here:
            // Note: done up to one cell before reaching the master, (i-1)<ColunaAnulaIni,
            // At the ANM cell only the heat exchange with the gas is considered,
            // from the first iteration on
            state.celulaG[j].calor.Tint = tmedi;
            state.celulaG[j].calor.Vint = 100;
            state.celulaG[j].calor.kint = leftCell.flui.CondGas(pmedi, tmedi);
            state.celulaG[j].calor.cpint = cpg;
            state.celulaG[j].calor.rhoint = rhog;
            state.celulaG[j].calor.viscint = leftCell.flui.ViscGas(pmedi, tmedi) * units::kPascalSecondPerCentipoise;
            state.celulaG[j].fluxcal = state.celulaG[j].calor.transperm(); // heat exchange in the annulus
            annulusResistance = state.celulaG[j].calor.resGlob;             // wall resistance
            // The heat flux itself is not of interest here, only the resistance
            // of the walls, from the casing towards the formation.
            leftCell.calor.Vextern1 = 100.;
        } else { // after the first iteration, only the heat exchange between the tubing and the annulus gas is considered,
            // through the tubing wall, of course
            annulusResistance = 0.;
            leftCell.calor.Vextern1 = state.celulaG[j].VGasR / state.celulaG[j].u1L;
        }
        leftCell.calor.kextern1 = state.celulaG[j].calor.kint;
        leftCell.calor.cpextern1 = state.celulaG[j].calor.cpint;
        leftCell.calor.rhoextern1 = state.celulaG[j].calor.rhoint;
        leftCell.calor.viscextern1 = state.celulaG[j].calor.viscint;
        if (state.iterperm == 0)
            leftCell.calor.Textern1 = state.celulaG[j].calor.Textern1; // on the first iteration, as the calculation
        // uses the whole well resistance, so the external temperature is the geothermal one
        else
            leftCell.calor.Textern1 = state.celulaG[j].temp; // on the following iterations, the ambient temperature
        // is the gas temperature
    }
    return annulusResistance;
}

double computeSteadyKineticTerm(const ThermalState &state, int i,
                                double ugsmed,
                                double ulsmed) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    double cinetico = 0;
    double ugmed0 = 0;
    double ulmed0 = 0;
    double ugmed = 0;
    double ulmed = 0;
    if (cell.acsr.tipo == kAccessoryNone && leftCell.acsr.tipo == kAccessoryNone && i > 2) {
        double dxCin = leftCell.dx;
        double diaaux = leftCell.duto.a;
        double areaaux = 0.25 * std::numbers::pi * diaaux * diaaux;

        if (leftCell.alf > 1e-3)
            ugmed = ugsmed / leftCell.alf;
        if (leftCell.alf < (1. - 1e-3))
            ulmed = ulsmed / (1. - leftCell.alf);

        if (state.celula[i - 2].alf > 1e-3) {
            ugmed0 = leftCell.QG / (areaaux);
            ugmed0 /= state.celula[i - 2].alf;
        }
        if (state.celula[i - 2].alf < (1. - 1e-3)) {
            ulmed0 = leftCell.QL / (areaaux);
            ulmed0 /= (1. - state.celula[i - 2].alf);
        }

        if (state.arq.nCompTotalUnidadesP / dxCin < kKineticTermMaximumLengthRatio)
            cinetico = (cell.MC - cell.Mliqini) * ugmed * (ugmed - ugmed0) / dxCin + cell.Mliqini * ulmed * (ulmed - ulmed0) / dxCin;
        else
            cinetico = 0;
    }
    return cinetico;
}

double computeSteadyLatentHeatTerm(const ThermalState &state, int i,
                                   double pmed, double tmed) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    double latentHeatTerm = 0.;
    if (isnan(leftCell.FonteMudaFase))
        leftCell.FonteMudaFase = 0.;
    double valTransMass = fabs(leftCell.FonteMudaFase);
    double sigTransMass = 1.;
    if (valTransMass > kPhaseChangeFloor)
        sigTransMass = leftCell.FonteMudaFase / valTransMass;
    if (state.arq.limTransMass < valTransMass)
        valTransMass = sigTransMass * state.arq.limTransMass;
    else
        valTransMass *= sigTransMass;
    if (cell.flui.dVaporMassFraction < (1 - 1e-15) && cell.flui.dVaporMassFraction > (1e-15)) {
        if (leftCell.acsr.tipo == kAccessoryGasInjection || leftCell.acsr.tipo == kAccessoryLiquidInjection || leftCell.acsr.tipo == kAccessoryInflowPerformance || leftCell.acsr.tipo == kAccessoryRadialPorous || leftCell.acsr.tipo == kAccessoryPorous2D) {
            leftCell.FonteMudaFase = 0.;
            valTransMass = 0.;
        }
        if (state.CalcLat > 0 && state.iterperm != 0 && state.arq.flashCompleto == 0) {
            latentHeatTerm = interpolateLatentHeat(state, pmed, tmed) * valTransMass;
        } else if ((state.arq.flashCompleto == 1 || state.arq.flashCompleto == 2) && state.CalcLat > 0 && state.iterperm != 0) {
            latentHeatTerm = (cell.flui.EntalpGas(pmed, tmed) -
                              cell.flui.EntalpLiq(pmed, tmed)) *
                             valTransMass;
        } else
            latentHeatTerm = 0;
    }

    return latentHeatTerm;
}

TemperatureSourceTerms computeReverseSteadySourceTerms(
    const ThermalState &state, int i, double pmed,
    double tmed, double dx) {
    Cel &rightCell = state.celula[i + 1];
    double tfonte = rightCell.temp;
    double cpgF;
    double razcpF;
    double cplF;

    if (rightCell.acsr.tipo == kAccessoryGasInjection) {
        tfonte = rightCell.acsr.injg.temp;
        cpgF = rightCell.acsr.injg.FluidoPro.CalorGas(pmed, tfonte);
        razcpF = rightCell.acsr.injg.FluidoPro.ConstAdG(pmed, tfonte);
        cplF = 0.;
    } else if (rightCell.acsr.tipo == kAccessoryLiquidInjection) {
        tfonte = rightCell.acsr.injl.temp;
        cpgF = 0.;
        razcpF = 1.;
        cplF = (1. - rightCell.acsr.injl.bet) * rightCell.acsr.injl.FluidoPro.CalorLiq(pmed, tmed) + rightCell.acsr.injl.bet * rightCell.acsr.injl.fluidocol.CalorLiq(pmed, tmed);
    } else if (rightCell.acsr.tipo == kAccessoryInflowPerformance) {
        tfonte = rightCell.acsr.ipr.Tres;
        cpgF = rightCell.acsr.ipr.FluidoPro.CalorGas(pmed, tmed);
        razcpF = rightCell.acsr.ipr.FluidoPro.ConstAdG(pmed, tmed);
        cplF = rightCell.acsr.ipr.FluidoPro.CalorLiq(pmed, tmed);
    } else if (rightCell.acsr.tipo == kAccessoryRadialPorous) {
        tfonte = rightCell.acsr.radialPoro.tRes;
        cpgF = rightCell.acsr.radialPoro.flup.CalorGas(pmed, tmed);
        razcpF = rightCell.acsr.radialPoro.flup.ConstAdG(pmed, tmed);
        cplF = rightCell.acsr.radialPoro.flup.CalorLiq(pmed, tmed);
    } else if (rightCell.acsr.tipo == kAccessoryPorous2D) {
        tfonte = rightCell.acsr.poroso2D.dados.tRes;
        cpgF = rightCell.acsr.poroso2D.dados.flup.CalorGas(pmed, tmed);
        razcpF = rightCell.acsr.poroso2D.dados.flup.ConstAdG(pmed, tmed);
        cplF = rightCell.acsr.poroso2D.dados.flup.CalorLiq(pmed, tmed);
    } else if (rightCell.acsr.tipo == kAccessoryLeak && rightCell.acsr.fontechk.abertura > 1e-6 &&
               (rightCell.fontemassCR + rightCell.fontemassGR + rightCell.fontemassLR) > 1e-9) {
        tfonte = rightCell.acsr.fontechk.tamb;
        cpgF = rightCell.acsr.fontechk.fluidoPamb.CalorGas(pmed, tmed);
        razcpF = rightCell.acsr.fontechk.fluidoPamb.ConstAdG(pmed, tmed);
        cplF = (1. - rightCell.acsr.fontechk.betISamb) *
                                       rightCell.acsr.fontechk.fluidoPamb.CalorLiq(pmed, tmed) +
                                   rightCell.acsr.fontechk.betISamb * rightCell.acsr.fontechk.fluidocol.CalorLiq(pmed, tmed);
    } else {
        clearSourceSpecificHeats(cpgF, razcpF,
                                 cplF);
    }

    double fontemassL = 0;
    if (rightCell.fontemassLR > 0.)
        fontemassL = rightCell.fontemassLR / dx;
    if (rightCell.fontemassCR > 0.)
        fontemassL += rightCell.fontemassCR / dx;
    fontemassL *= (cplF) * (tfonte - rightCell.temp);

    double fontemassG = rightCell.fontemassGR / dx;
    if (fontemassG > 0.)
        fontemassG *= (cpgF / razcpF) * (tfonte - rightCell.temp);
    else
        fontemassG = 0;
    return TemperatureSourceTerms{.fontemassG = fontemassG,
                                  .fontemassL = fontemassL};
}

double computeReverseSteadyKineticTerm(
    const ThermalState &state, int i,
    double ugsmed,
    double ulsmed) {
    Cel &cell = state.celula[i];
    Cel &rightCell = state.celula[i + 1];
    double cinetico = 0;
    double ugmed0 = 0;
    double ulmed0 = 0;
    double ugmed = 0;
    double ulmed = 0;
    if (cell.acsr.tipo == kAccessoryNone && rightCell.acsr.tipo == kAccessoryNone && i < state.ncel) {
        double dxCin = rightCell.dx;
        double diaaux = rightCell.duto.a;
        double areaaux = 0.25 * std::numbers::pi * diaaux * diaaux;

        if (rightCell.alf > 1e-3)
            ugmed = ugsmed / rightCell.alf;
        if (rightCell.alf < (1. - 1e-3))
            ulmed = ulsmed / (1. - rightCell.alf);

        if (cell.alf > 1e-3) {
            ugmed0 = fabs(cell.QG) / (areaaux);
            ugmed0 /= cell.alf;
        }
        if (cell.alf < (1. - 1e-3)) {
            ulmed0 = fabs(cell.QL) / (areaaux);
            ulmed0 /= (1. - cell.alf);
        }

        cinetico = -fabs(cell.MC - cell.Mliqini) * ugmed * (ugmed - ugmed0) / dxCin -
                      fabs(cell.Mliqini) * ulmed * (ulmed - ulmed0) / dxCin;
    }
    return cinetico;
}

double computeReverseSteadyLatentHeatTerm(const ThermalState &state, int i,
                                          double pmed, double tmed) {
    Cel &cell = state.celula[i];
    Cel &rightCell = state.celula[i + 1];
    double latentHeatTerm = 0.;
    if (cell.flui.dVaporMassFraction < (1 - 1e-15) && cell.flui.dVaporMassFraction > (1e-15)) {
        if (rightCell.acsr.tipo == kAccessoryGasInjection || rightCell.acsr.tipo == kAccessoryLiquidInjection || rightCell.acsr.tipo == kAccessoryInflowPerformance || rightCell.acsr.tipo == kAccessoryRadialPorous || rightCell.acsr.tipo == kAccessoryPorous2D)
            rightCell.FonteMudaFase =
                0.;
        if (state.CalcLat > 0 && state.iterperm != 0 && state.arq.flashCompleto == 0) {
            latentHeatTerm = -interpolateLatentHeat(state, pmed, tmed) * rightCell.FonteMudaFase;
        } else if ((state.arq.flashCompleto == 1 || state.arq.flashCompleto == 2) && state.CalcLat > 0 && state.iterperm != 0) {
            latentHeatTerm = -(cell.flui.EntalpGas(pmed, tmed) -
                               cell.flui.EntalpLiq(pmed, tmed)) *
                             rightCell.FonteMudaFase;
        } else
            latentHeatTerm = 0;
    }
    return latentHeatTerm;
}

double applyReverseSteadyAnnulusCoupling(
    const ThermalState &state, int i,
    double pmedi, double tmedi,
    double cpg, double rhog) {
    Cel &rightCell = state.celula[i + 1];
    double annulusResistance = 0.;
    // checks if coupling with the annular space exists:
    if (state.arq.lingas == 1 && (i + 1 <= state.ColunaAnulaIni && i + 1 >= state.ColunaAnulaFim)) {
        int j = state.ColunaAnulaIni + state.AnulaColunaIni - (i + 1);
        // in case there is coupling:

        if (state.iterperm == 0 && (i + 1) > state.ColunaAnulaFim) {
            // On the first iteration, include casing, cement, and formation resistance.
            // Later iterations consider only heat transfer between the tubing and annular gas.
            // For the coupled model, obtain the external resistance from the annulus heat-transfer model.
            // Apply this up to the cell before the master valve to improve the ANM temperature estimate.
            // At the ANM cell, consider only heat transfer with the gas from the first iteration.
            state.celulaG[j].calor.Tint = tmedi;
            state.celulaG[j].calor.Vint = 100;
            state.celulaG[j].calor.kint = rightCell.flui.CondGas(pmedi, tmedi);
            state.celulaG[j].calor.cpint = cpg;
            state.celulaG[j].calor.rhoint = rhog;
            state.celulaG[j].calor.viscint = rightCell.flui.ViscGas(pmedi, tmedi) * units::kPascalSecondPerCentipoise;
            state.celulaG[j].fluxcal = state.celulaG[j].calor.transperm(); // heat exchange in the annulus
            annulusResistance = state.celulaG[j].calor.resGlob;             // wall resistance
            // Only the thermal resistance from the casing to the formation is needed, not the actual heat flow.
            rightCell.calor.Vextern1 = 100.;
        } else { // After the first iteration, consider only heat transfer between the tubing and annular gas.
            // Through the tubing wall.
            annulusResistance = 0.;
            rightCell.calor.Vextern1 = state.celulaG[j].VGasR / state.celulaG[j].u1L;
        }
        rightCell.calor.kextern1 = state.celulaG[j].calor.kint;
        rightCell.calor.cpextern1 = state.celulaG[j].calor.cpint;
        rightCell.calor.rhoextern1 = state.celulaG[j].calor.rhoint;
        rightCell.calor.viscextern1 = state.celulaG[j].calor.viscint;
        if (state.iterperm == 0)
            rightCell.calor.Textern1 = state.celulaG[j].calor.Textern1; // on the first iteration, as the calculation
        // uses the whole well resistance, so the external temperature is the geothermal one
        else
            rightCell.calor.Textern1 = state.celulaG[j].temp; // on the following iterations, the ambient temperature
        // is the gas temperature
    }
    return annulusResistance;
}

[[nodiscard]] SourceEnthalpy upstreamSourceEnthalpyOf(const ThermalState &state, int i) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    double tfonte = cell.temp;
    double hgF;
    double hlF;
    double hcF = 0.;
    if ((*cell.acsrL).tipo == kAccessoryChoke) {
        if ((*cell.acsrL).chk.AreaGarg < state.arq.master1.razareaativ * cell.dutoL.area && (*cell.acsrL).chk.AreaGarg > 1e-5 * cell.dutoL.area) {
            double tE = leftCell.temp;
            double alfE = leftCell.alf;
            double betE = leftCell.bet;

            double rholp = leftCell.flui.MasEspLiq(leftCell.pres, leftCell.temp);
            double rholc = leftCell.fluicol.MasEspFlu(leftCell.pres, leftCell.temp);
            double rholmix = (1 - betE) * rholp + betE * rholc;

            double alfJ = cell.alf;
            double betJ = cell.bet;
            double rholpJ = cell.flui.MasEspLiq(cell.pres, cell.temp);
            double rholcJ = cell.fluicol.MasEspFlu(cell.pres, cell.temp);
            double rholmixJ = (1 - betJ) * rholpJ + betJ * rholcJ;

            const double upstreamGasDensity = leftCell.flui.MasEspGas(leftCell.pres, leftCell.temp);
            double hidroM = sin(leftCell.duto.teta) * (0.5 * leftCell.dx) * (rholmix * (1 - alfE) + alfE * upstreamGasDensity) * kGravity / 98600.;
            double hidroJ = sin(cell.duto.teta) * (0.5 * cell.dx) * (rholmixJ * (1 - alfJ) + alfJ * cell.flui.MasEspGas(cell.pres, cell.temp)) * kGravity / 98600.;

            double tit = alfE * upstreamGasDensity / (upstreamGasDensity * alfE + rholmix * (1. - alfE));

            double jtlM = (1. - betE) * leftCell.flui.JTL(leftCell.pres - hidroM, leftCell.temp) - betE / rholcJ;
            double jtgM = leftCell.flui.JTG(leftCell.pres - hidroM, leftCell.temp);
            tfonte = tE + ((1. - tit) * jtlM + tit * jtgM) * (cell.pres + hidroJ - leftCell.pres - hidroM);

            hgF = leftCell.flui.EntalpGas(leftCell.pres, tfonte);
            hlF = leftCell.flui.EntalpLiq(leftCell.pres, tfonte);
            hcF = leftCell.fluicol.CalorLiq(leftCell.pres, tfonte) * tfonte;

        } else {
            tfonte = cell.temp;
            hgF = leftCell.flui.EntalpGas(leftCell.pres, leftCell.temp);
            hlF = leftCell.flui.EntalpLiq(leftCell.pres, leftCell.temp);
            hcF = leftCell.fluicol.CalorLiq(leftCell.pres, leftCell.temp) * tfonte;
        }
    } else if ((*cell.acsrL).tipo == kAccessoryVolumetricPump) {

        double n = (*cell.acsrL).bvol.npoli;
        double ypres = (cell.pres) / (leftCell.pres);
        tfonte = leftCell.temp * pow(ypres, (n - 1) / n);

        hgF = leftCell.flui.EntalpGas(leftCell.pres, tfonte);
        hlF = leftCell.flui.EntalpLiq(leftCell.pres, tfonte);
        hcF = leftCell.fluicol.CalorLiq(leftCell.pres, tfonte) * tfonte;

    } else {
        hgF = 0.;
        hlF = 0.;
    }
    return SourceEnthalpy{.hgF = hgF,
                          .hlF = hlF,
                          .hcF = hcF};
}

int thermalCouplingIndexOf(const ThermalState &state, int cellIndex) {
    for (int couplingIndex = 0; couplingIndex < state.arq.nacop; couplingIndex++) {
        if (cellIndex == state.arq.celAcop[couplingIndex].indCel)
            return couplingIndex;
    }
    return -1;
}

void updateInletBoundaryFlowPartition(
    const ThermalState &state, const ThermalDependencies &dependencies, int cellIndex, Vcr<int> &bifurcationFlags, int explicitMode) {
    Cel &cell = state.celula[cellIndex];
    if (state.arq.ConContEntrada == 0) {
        state.celula[1].alfL = state.celula[0].alf;
        state.celula[0].alfL = state.celula[0].alf;
        state.celula[1].betL = state.celula[0].bet;
        state.celula[0].betL = state.celula[0].bet;
        state.celula[0].term1 = 0.;
        state.celula[0].term2 = 0.;
        state.celula[0].term1L = 0.;
        state.celula[0].term2L = 0.;
        cell.alfI = 1.;
    } else {

        double pmed;
        pmed = state.presE;

        double meanTemperature;
        if (state.celula[0].QL < 0.)
            meanTemperature = cell.temp;
        else
            meanTemperature = state.tempE;

        double rg = state.celula[0].flui.MasEspGas(state.presE, state.tempE);
        double rl = state.celula[0].flui.MasEspLiq(state.presE, state.tempE);
        double rcis = state.celula[0].fluicol.MasEspFlu(state.presE, state.tempE);

        double rlmist = state.betaE * rcis + (1 - state.betaE) * rl;
        state.alfE = (-state.titE * rlmist / (state.titE * rg - rg - state.titE * rlmist)) / (state.celula[0].c0);
        cell.alfI = state.alfE;

        double betI;
        double tensup1;
        if (cell.QL < 0.) {
            betI = cell.betPigE;
            rl = (1 - betI) * cell.flui.MasEspLiq(pmed, meanTemperature) + betI * cell.fluicol.MasEspFlu(pmed, meanTemperature);
            tensup1 = (1 - betI) * cell.flui.TensSuper(pmed, meanTemperature) + betI * cell.fluicol.TensSuper(pmed, meanTemperature);
        } else {
            betI = state.betaE;
            rl = (1 - betI) * (*cell.fluiL).MasEspLiq(pmed, meanTemperature) + betI * cell.fluicol.MasEspFlu(pmed, meanTemperature);
            tensup1 = (1 - betI) * (*cell.fluiL).TensSuper(pmed, meanTemperature) + betI * cell.fluicol.TensSuper(pmed, meanTemperature);
        }

        double amed;
        if (cell.QG >= 0) {
            amed = cell.duto.area;
            rg = (*cell.fluiL).MasEspGas(pmed, meanTemperature);
        } else {
            rg = cell.flui.MasEspGas(pmed, meanTemperature);
            amed = cell.duto.area;
        }
        double ugs = cell.QG / (amed);
        double uls = cell.QL / (amed);

        double inclinationAngle = cell.duto.teta;
        double sinal = 1.;
        if (inclinationAngle < 0.)
            sinal = -1.;
        double xc0 = 2.;
        double ud = sinal * 0.0246 * cos(inclinationAngle) + 1.606 * pow(kGravity * tensup1 * (rl - rg) / (rl * rl), 0.25) * sin(inclinationAngle);

        double amedR = cell.dutoR.area;
        double razdxR = cell.dx / (cell.dxR + cell.dx);
        double pmedR = cell.presauxR;
        double tmedR = cell.temp * razdxR + cell.tempL * (1. - razdxR);
        double betIR = cell.betPigD;
        if (cell.QLR < 0.)
            betIR = state.celula[cellIndex + 1].betPigE;

        (void)cell.flui.MasEspGas(pmedR, tmedR);
        double rlR = (1 - betIR) * cell.flui.MasEspLiq(pmedR, tmedR) + betIR * cell.fluicol.MasEspFlu(pmedR, tmedR);
        double uls1 = (cell.MliqiniR) / (rlR * amedR);

        selectAndApplyInletBoundaryFlowRegime(
            state, dependencies, cellIndex, bifurcationFlags, xc0, ud, ugs, uls, uls1,
            rg, rl, amed, explicitMode);
        state.celula[1].term1L = cell.term1;
        state.celula[1].term2L = cell.term2;

        state.celula[1].alfL = state.celula[0].alf;
        state.celula[0].alfL = state.alfE;
        state.celula[1].betL = state.celula[0].bet;
        state.celula[0].betL = state.betaE;
    }
}

double axisymmetricHeatFluxOf(const ThermalState &state, int i,
                             TransCal &heatTransfer, bool useDirichletBoundary) {
    int acopAxi = -1;
    for (int iaxi = 0; iaxi < state.arq.nAxiSim; iaxi++) {
        if (i == state.arq.indAxiSim[iaxi]) {
            acopAxi = iaxi;
            break;
        }
    }
    if (acopAxi == -1)
        return heatTransfer.transtrans();

    const double heatFlux = -state.axisymmetricSolver.dados->qAcop[acopAxi];
    if (useDirichletBoundary && state.axisymmetricSolver.dados->acopDirichlet != 0)
        return heatTransfer.transtrans(1, heatFlux);
    heatTransfer.transtransAxiSim(heatFlux);
    return heatFlux;
}

double temperatureHeatFluxOf(const ThermalState &state, int i, int steadyStateMode) {
    Cel &cell = state.celula[i];
    double fluxcal = 0.;
    if ((state.arq.modoDifus3D == 0 &&
         (state.arq.pocoTermAxiSim == 0 || state.arq.nAxiSim == 0 || state.arq.anulAxiSim == 1)) ||
        steadyStateMode != 0) {
        if (steadyStateMode == 0)
            fluxcal = cell.calor.transtrans();
        else
            fluxcal = cell.calor.transperm();
        if (state.productionNetworkCoupled == 1 && i >= state.SecPrimIniRedeP && i <= state.SecPrimFimRedeP) {
            fluxcal -= cell.fluxcalAcopRedeP;
        }
    } else if (state.arq.modoDifus3D == 1 ||
               (state.arq.pocoTermAxiSim == 1 && state.arq.nAxiSim > 0 && state.arq.anulAxiSim == 0)) {
        if (state.arq.modoDifus3D == 1) {
            const int acoplado = thermalCouplingIndexOf(state, i);
            if (acoplado == -1) {
                if (state.arq.pocoTermAxiSim == 0 || state.arq.nAxiSim == 0 || state.arq.anulAxiSim == 1)
                    fluxcal = cell.calor.transtrans();
                else
                    fluxcal = axisymmetricHeatFluxOf(state, i, cell.calor, true);
            } else {
                int iacop1 = state.acertaIndAcop[acoplado];
                fluxcal = -state.arq.celAcop[acoplado].FE * state.poisson3D.dados.qTotal[iacop1] / cell.dx;
            }
        } else {
            fluxcal = axisymmetricHeatFluxOf(state, i, cell.calor, false);
        }
    }
    return fluxcal;
}

double temperaturePressureGradientOf(const ThermalState &state, int i,
                                     const TemperatureBalance &balance) {
    Cel &cell = state.celula[i];
    double dpdx;
    if (i < state.ncel - 1)
        dpdx = 2. * (state.celula[i + 1].presaux - cell.pres) * units::kPascalPerKgfPerCm2 / cell.dx;
    else if (i == state.ncel - 1 && state.chokeSup.AreaGarg > 0.5 * state.celula[state.ncel - 1].duto.area)
        dpdx = 2. * (state.celula[i + 1].presaux - cell.pres) * units::kPascalPerKgfPerCm2 / cell.dx;
    else
        dpdx = 2. * (cell.pres - cell.presaux) * units::kPascalPerKgfPerCm2 / cell.dx;
    if (i > 0 && i < state.ncel && state.celula[i - 1].acsr.tipo == kAccessoryChoke &&
        state.celula[i - 1].acsr.chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * cell.duto.area)
        dpdx = 2. * (state.celula[i + 1].presaux - cell.pres) * units::kPascalPerKgfPerCm2 / cell.dx;
    else if (i > 0 && cell.acsr.tipo == kAccessoryChoke &&
             cell.acsr.chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * cell.duto.area) {
        dpdx = (cell.pres - state.celula[i - 1].pres) * units::kPascalPerKgfPerCm2 / balance.dxmed;
    } else if (i == 0)
        dpdx = 2. * (state.celula[i + 1].presaux - cell.pres) * units::kPascalPerKgfPerCm2 / cell.dx;
    return dpdx;
}

double temperatureSpatialGradientOf(const ThermalState &state, int i,
                                    const TemperatureBalance &balance, double &pressureGradient) {
    Cel &cell = state.celula[i];
    double dtdx = 0.;
    if (i > 0)
        dtdx = (cell.temp - state.celula[i - 1].tempini) / balance.dxmed;

    if (i < state.ncel)
        if (cell.VTemper < 0) {
            const Cel &rightCell = state.celula[i + 1];
            dtdx = (rightCell.tempini - cell.temp) / (0.5 * (rightCell.dx + cell.dx));
        }
    if (cell.acsr.tipo == kAccessoryChoke && cell.acsr.chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * cell.duto.area && cell.VTemper <= 0)
        dtdx = 0.;
    if (i > 0 && state.celula[i - 1].acsr.tipo == kAccessoryChoke &&
        state.celula[i - 1].acsr.chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * state.celula[i - 1].duto.area && cell.VTemper >= 0) {
        if (i < state.ncel) {
            const Cel &rightCell = state.celula[i + 1];
            dtdx = 0 * (rightCell.tempini - cell.temp) / (0.5 * (rightCell.dx + cell.dx));
        } else {
            dtdx = 0.;
        }
    }
    if ((i <= 1 && cell.VTemper <= 0) || (i == state.ncel && cell.VTemper <= 0))
        dtdx = 0.;
    if (i > 0 && cell.acsr.tipo == kAccessoryVolumetricPump && cell.acsr.bvol.freq > 1.) {
        pressureGradient = (cell.pres - state.celula[i - 1].pres) * units::kPascalPerKgfPerCm2 / balance.dxmed;
    }
    return dtdx;
}

double computeTemperatureLatentHeatTerm(const ThermalState &state, int cellIndex) {
    Cel &cell = state.celula[cellIndex];
    double latente;
    double valTransMass = fabs(cell.FonteMudaFase);
    double sigTransMass = 1.;
    if (valTransMass > kPhaseChangeFloor)
        sigTransMass = cell.FonteMudaFase / valTransMass;
    if (state.arq.limTransMass < valTransMass)
        valTransMass = sigTransMass * state.arq.limTransMass;
    else
        valTransMass *= sigTransMass;
    if (state.CalcLat > 0 && state.arq.flashCompleto == 0) {
        latente = interpolateLatentHeat(state, cell.presini, cell.temp) * valTransMass;
    } else if ((state.arq.flashCompleto == 1 || state.arq.flashCompleto == 2) && state.CalcLat > 0)
        latente = (cell.flui.EntalpGas(cell.presini, cell.temp) -
                          cell.flui.EntalpLiq(cell.presini, cell.temp)) *
                         valTransMass;
    else
        latente = 0;

    if (state.arq.latente == 0)
        latente = 0.;
    else if (state.arq.condlatente == 0 && latente < 0)
        latente = 0.;
    return latente;
}

double computeThermalMassTransferKineticTerm(
    const ThermalState &state, int i, double ugsmed,
    double ulsmed) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    double cinetico = 0;
    double ugmed0 = 0;
    double ulmed0 = 0;
    double ugmed = 0;
    double ulmed = 0.;
    if (cell.acsr.tipo == kAccessoryNone && leftCell.acsr.tipo == kAccessoryNone && i > 1) {

        double dxCin = leftCell.dx;
        double diaaux = leftCell.duto.a;
        double areaaux = 0.25 * std::numbers::pi * diaaux * diaaux;

        double alf;
        if (cell.QL > 0)
            alf = leftCell.alf;
        else
            alf = cell.alf;
        double alf0;
        if (leftCell.QL > 0)
            alf0 = state.celula[i - 2].alf;
        else
            alf0 = leftCell.alf;

        if (alf0 > 1e-3) {
            ugmed0 = leftCell.QG / (areaaux);
            ugmed0 /= alf0;
        }

        if (alf0 < 1. - 1e-3) {
            ulmed0 = leftCell.QL / (areaaux);
            ulmed0 /= (1. - alf0);
        }

        if (alf > 1e-3) {
            ugmed = ugsmed;
            ugmed /= alf;
        }

        if (alf < 1. - 1e-3) {
            ulmed = ulsmed;
            ulmed /= (1. - alf);
        }

        cinetico = (cell.MC - leftCell.Mliqini) * ugmed * (ugmed - ugmed0) / dxCin + leftCell.Mliqini * ulmed * (ulsmed - ulmed0) / dxCin;
    }
    return cinetico;
}

void advanceSteadyTemperatureSubsteps(const ThermalState &state, int i,
                                      const SteadyTemperatureStep &step, double parcenerg2) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    const double pmed = step.pmed;
    const double alfmed = step.alfmed;
    const double betmed = step.betmed;
    const double rhol = step.rhol;
    const double rhog = step.rhog;
    const double liquidSpecificHeat = step.cpl;
    const double cpg = step.cpg;
    const double ugsmed = step.ugsmed;
    const double ulsmed = step.ulsmed;
    const double dxmed = step.dxmed;
    const double dTdLmed = step.dTdLmed;
    const double coefdxT = step.coefdxT;
    const double resanul = step.resanul;
    const double sinalJ = step.sinalJ;
    const double parcenerg1 = step.parcenerg1;
    double condliq;
    double viscliq;
    double fluxcal;
    int npasso;
    double dxpasso;
    double limiteEstab = fabs(coefdxT) / dTdLmed;
    if (dxmed / (leftCell.calor.resGlob + resanul) < (limiteEstab + 0. * 1000.)) { // Thermal resistance is not low.
        npasso = 1;
        dxpasso = dxmed;
    } else {
        // For low thermal resistance, determine the number of temperature update steps.
        npasso = (dxmed / (leftCell.calor.resGlob + resanul)) / (limiteEstab + 0 * 1000) + 1;
        dxpasso = dxmed / npasso; // cell divided into npassos
    }
    double temppasso = dxpasso * (-(-leftCell.temp) / dxpasso + parcenerg1 + parcenerg2); // first step
    for (int j = 1; j < npasso; j++) {                                                                                                   // next steps
        // Keep all energy terms except heat flow, which is recalculated at each step.
        leftCell.calor.Tint = temppasso;
        leftCell.calor.Vint = ugsmed + ulsmed;
        condliq = (1. - betmed) * leftCell.flui.CondLiq(pmed, temppasso) + betmed * leftCell.fluicol.CondLiq(pmed, temppasso);
        leftCell.calor.kint = condliq * (1 - alfmed) + leftCell.flui.CondGas(pmed, temppasso) * alfmed;
        leftCell.calor.cpint = liquidSpecificHeat * (1 - alfmed) + cpg * alfmed;
        leftCell.calor.rhoint = rhol * (1 - alfmed) + rhog * alfmed;
        viscliq = (1. - betmed) * leftCell.flui.ViscOleo(pmed, temppasso) + betmed * leftCell.fluicol.VisFlu(pmed, temppasso);
        leftCell.calor.viscint = viscliq * (1 - alfmed) * units::kPascalSecondPerCentipoise + leftCell.flui.ViscGas(pmed, temppasso) * alfmed * units::kPascalSecondPerCentipoise;
        if (state.iterperm != 0 && state.arq.lingas == 1 && (i - 1 <= state.ColunaAnulaIni && i - 1 >= state.ColunaAnulaFim)) {
            int k = state.ColunaAnulaIni + state.AnulaColunaIni - (i - 1);
            double dtext = (state.celulaG[k - 1].temp - state.celulaG[k].temp) / npasso;
            leftCell.calor.Textern1 = state.celulaG[k].temp + (j - 1) * dtext;
        }
        fluxcal = sinalJ * leftCell.calor.transperm(resanul);
        leftCell.fluxcalmed += fluxcal;
        parcenerg2 = dTdLmed * (fluxcal) / coefdxT;
        temppasso = dxpasso * (-(-temppasso) / dxpasso + parcenerg1 + parcenerg2);
    }

    cell.temp = temppasso;
    leftCell.fluxcalmed /= npasso;
    leftCell.fluxcalmed = 1. * leftCell.fluxcalmed;

    if (cell.temp < kMinimumTemperatureCelsius)
        cell.temp = kMinimumTemperatureCelsius;
    if (cell.temp > kMaximumTemperatureCelsius)
        cell.temp = kMaximumTemperatureCelsius;
}

void advanceReverseSteadyTemperatureSubsteps(const ThermalState &state, int i,
                                             const SteadyTemperatureStep &step, double parcenerg2) {
    Cel &cell = state.celula[i];
    Cel &rightCell = state.celula[i + 1];
    const double pmed = step.pmed;
    const double alfmed = step.alfmed;
    const double betmed = step.betmed;
    const double rhol = step.rhol;
    const double gasDensity = step.rhog;
    const double cpl = step.cpl;
    const double cpg = step.cpg;
    const double ugsmed = step.ugsmed;
    const double ulsmed = step.ulsmed;
    const double dxmed = step.dxmed;
    const double dTdLmed = step.dTdLmed;
    const double coefdxT = step.coefdxT;
    const double resanul = step.resanul;
    const double sinalJ = step.sinalJ;
    const double parcenerg1 = step.parcenerg1;
    double condliq;
    double viscliq;
    double fluxcal;
    int npasso;
    double dxpasso;
    double limiteEstab = fabs(coefdxT) / dTdLmed;
    if (dxmed / (rightCell.calor.resGlob + resanul) < (limiteEstab + 0. * 1000.)) {
        npasso = 1;
        dxpasso = dxmed;
    } else { // small thermal resistance: determines in how many steps
        // the temperature advance is made
        npasso = (dxmed / (rightCell.calor.resGlob + resanul)) / (limiteEstab + 0 * 1000) + 1;
        dxpasso = dxmed / npasso; // cell divided into npassos
    }
    double temppasso = dxpasso * (-(-rightCell.temp) / dxpasso + parcenerg1 + parcenerg2); // first step
    for (int j = 1; j < npasso; j++) {                                                                                                    // following steps
        // the energy terms are kept, except the heat flux, which is
        // re-evaluated at each step:
        rightCell.calor.Tint = temppasso;
        rightCell.calor.Vint = ugsmed + ulsmed;
        condliq = (1. - betmed) * rightCell.flui.CondLiq(pmed, temppasso) + betmed * rightCell.fluicol.CondLiq(pmed, temppasso);
        rightCell.calor.kint = condliq * (1 - alfmed) + rightCell.flui.CondGas(pmed, temppasso) * alfmed;
        rightCell.calor.cpint = cpl * (1 - alfmed) + cpg * alfmed;
        rightCell.calor.rhoint = rhol * (1 - alfmed) + gasDensity * alfmed;
        viscliq = (1. - betmed) * rightCell.flui.ViscOleo(pmed, temppasso) + betmed * rightCell.fluicol.VisFlu(pmed, temppasso);
        rightCell.calor.viscint = viscliq * (1 - alfmed) * units::kPascalSecondPerCentipoise + rightCell.flui.ViscGas(pmed, temppasso) * alfmed * units::kPascalSecondPerCentipoise;
        if (state.iterperm != 0 && state.arq.lingas == 1 && (i + 1 <= state.ColunaAnulaIni && i + 1 >= state.ColunaAnulaFim)) {
            int k = state.ColunaAnulaIni + state.AnulaColunaIni - (i + 1);
            double dtext = (state.celulaG[k].temp - state.celulaG[k - 1].temp) / npasso;
            rightCell.calor.Textern1 = state.celulaG[k].temp + (j - 1) * dtext;
        }
        fluxcal = sinalJ * rightCell.calor.transperm(resanul);
        rightCell.fluxcalmed += fluxcal;
        parcenerg2 = dTdLmed * (fluxcal) / coefdxT;
        temppasso = dxpasso * (-(-temppasso) / dxpasso + parcenerg1 + parcenerg2);
    }

    cell.temp = temppasso;
    rightCell.fluxcalmed /= npasso;
    rightCell.fluxcalmed = 1. * rightCell.fluxcalmed;

    if (cell.temp < kMinimumTemperatureCelsius)
        cell.temp = kMinimumTemperatureCelsius;
    if (cell.temp > kMaximumTemperatureCelsius)
        cell.temp = kMaximumTemperatureCelsius;
}

void prepareTransientOutletFlow(const ThermalState &state) {
    if (((*state.vg1dSP).chaverede == 0 || state.noextremo == 1 || (*state.vg1dSP).chaveRedeParalela == 1) && state.arq.chkv == 0) {
        if (state.celula[state.ncel - 1].MliqiniR < 0) {
            state.celula[state.ncel - 1].MR = state.celula[state.ncel - 1].MR - state.celula[state.ncel - 1].MliqiniR;
            state.celula[state.ncel - 1].MliqiniR = 0;
            state.celula[state.ncel - 1].term1R = 0;
            state.celula[state.ncel - 1].term2R = 0;
            state.celula[state.ncel].MC = state.celula[state.ncel].MC - state.celula[state.ncel].Mliqini;
            state.celula[state.ncel].Mliqini = 0;
            state.celula[state.ncel].term1 = 0;
            state.celula[state.ncel].term2 = 0;
        }
        if (state.celula[state.ncel - 1].QLR < 0 && (state.masChkSup == 0 || state.aberto == 1)) {
            state.celula[state.ncel - 1].QLR = 0;
            state.celula[state.ncel].QL = 0;
        }
    } else if (state.arq.chkv == 1 && (state.masChkSup == 0 || state.masChkSup == 1)) {
        if (state.celula[state.ncel - 1].MliqiniR < 0) {
            state.celula[state.ncel - 1].MR = 0.;
            state.celula[state.ncel - 1].MliqiniR = 0;
            state.celula[state.ncel - 1].term1R = 0;
            state.celula[state.ncel - 1].term2R = 0;
            state.celula[state.ncel].MC = 0.;
            state.celula[state.ncel].Mliqini = 0;
            state.celula[state.ncel].term1 = 0;
            state.celula[state.ncel].term2 = 0;
        }
        if (state.celula[state.ncel - 1].QLR < 0 && (state.masChkSup == 0 || state.aberto == 1)) {
            state.celula[state.ncel - 1].QLR = 0;
            state.celula[state.ncel].QL = 0;
        }
    }
}

void advanceCoupledThermalField(const ThermalState &state, int cycle, int maximumCycle) {
    CapturaExcecao capturaOmp;
#pragma omp parallel for num_threads((*state.vg1dSP).ntrd)
    for (int cellIndex = 0; cellIndex <= state.ncel; cellIndex++) {
        try {
            const int coupled = thermalCouplingIndexOf(state, cellIndex);
            if (coupled != -1) {
                prepareNonDimensionalHeatDiffusion(state, cellIndex);
                const int nextCouplingIndex = state.acertaIndAcop[coupled];
                state.poisson3D.dados.tInt[nextCouplingIndex] = state.celula[cellIndex].temp;
                const double cellInterfaceCoefficient = state.celula[cellIndex].calor.hInt();
                state.poisson3D.dados.hI[nextCouplingIndex] = cellInterfaceCoefficient;
            }
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();
    if (cycle < maximumCycle || maximumCycle == 0 || state.dtCicMin != state.dt) {
        if (cycle == maximumCycle && maximumCycle > 0)
            state.poisson3D.FeiticoDoTempo();
        state.poisson3D.transientePoisson(state.dt);
    }
    refreshTemperatureField(state);
}

MassTransferWaterCuts prepareMassTransferDonors(
    const ThermalState &state, int i, bool leftCellHasNegativeLiquidMassFlowRate,
    ProFlu &flue, ProFlu &flud) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    double fwd;
    double fwe;
    double boC = leftCell.flui.BOFunc(
        leftCell.pres, leftCell.temp);
    double baC = leftCell.flui.BAFunc(
        leftCell.pres, leftCell.temp);
    double fwC = leftCell.flui.BSW * baC /
                              (boC + baC * leftCell.flui.BSW -
                               leftCell.flui.BSW * boC);
    if (cell.Mliqini < 0.) {
        flud = cell.flui;
        double bo1 = flud.BOFunc(cell.pres, cell.temp);
        double ba1 = flud.BAFunc(cell.pres, cell.temp);
        fwd = flud.BSW * ba1 / (bo1 + ba1 * flud.BSW - flud.BSW * bo1);
    } else {
        flud = leftCell.flui;
        double bo1 = flud.BOFunc(
            leftCell.pres, leftCell.temp);
        double ba1 = flud.BAFunc(
            leftCell.pres, leftCell.temp);
        fwd = flud.BSW * ba1 / (bo1 + ba1 * flud.BSW - flud.BSW * bo1);
    }
    if (leftCellHasNegativeLiquidMassFlowRate) {
        flue = leftCell.flui;
        double bo0 = flue.BOFunc(
            leftCell.pres, leftCell.temp);
        double ba0 = flue.BAFunc(
            leftCell.pres, leftCell.temp);
        fwe = flue.BSW * ba0 / (bo0 + ba0 * flue.BSW - flue.BSW * bo0);

    } else {
        if (i > 1) {
            flue = state.celula[i - 2].flui;
            double bo0 = flue.BOFunc(
                state.celula[i - 2].pres, state.celula[i - 2].temp);
            double ba0 = flue.BAFunc(
                state.celula[i - 2].pres, state.celula[i - 2].temp);
            fwe = flue.BSW * ba0 /
                                       (bo0 + ba0 * flue.BSW - flue.BSW * bo0);
        } else {
            flue = leftCell.flui;
            double bo0 = flue.BOFunc(
                leftCell.pres, leftCell.temp);
            double ba0 = flue.BAFunc(
                leftCell.pres, leftCell.temp);
            fwe = flue.BSW * ba0 /
                                       (bo0 + ba0 * flue.BSW - flue.BSW * bo0);
        }
    }
    return MassTransferWaterCuts{fwd, fwe, fwC};
}

void updateEquilibriumMassTransferDerivatives(
    const ThermalState &state, int i,
    const ProFlu &flue, const ProFlu &flud,
    const DistributedMassTransferProperties &properties,
    const DistributedMassTransferCoefficients &coefficients, const MassTransferFaceState &previousFace) {
    const double ativa = coefficients.ativa;
    const double acop = coefficients.acop;
    const double A1 = coefficients.A1;
    const double rhol0 = previousFace.liquidDensity;
    const double boL = previousFace.oilVolumeFactor;
    const double rsL = previousFace.solutionGasRatio;
    const double DRsBoL = previousFace.solutionGasPressureDerivative;
    const double fwd = properties.fwd;
    const double fwe = properties.fwe;
    const double fwC = properties.fwC;
    const double betI = properties.betI;
    const double betL = properties.betL;
    const double rhol = properties.rhol;
    const double boR = properties.boR;
    const double rsR = properties.rsR;
    const double DRsBoR =
        properties.DRsBoR;
    const double boM = properties.boM;
    const double rsM = properties.rsM;
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    cell.DTransDxR =
        -((1 - betI) * (flud.rDgD) * flud.Deng * kAirDensityAtStandardConditions *
          (1. - fwd) * rsR * (6.29 / 35.31467) / boR) /
        (rhol * leftCell.dx);
    cell.DtransDxLinear =
        -acop * cell.QL *
            ((1 - betI) * (flud.rDgD) * flud.Deng * kAirDensityAtStandardConditions *
             (1. - fwd) * (6.29 / 35.31467) *
             (DRsBoR * cell.dpresaux)) /
            (leftCell.dx) +
        acop * cell.QL *
            ((1 - betI) * (flud.rDgD) * flud.Deng * kAirDensityAtStandardConditions *
             (1. - fwd) * (6.29 / 35.31467) *
             (DRsBoR * cell.presaux)) /
            (leftCell.dx);
    cell.DTransDxRp =
        -acop * cell.QL *
        ((1 - betI) * (flud.rDgD) * flud.Deng * kAirDensityAtStandardConditions *
         (1. - fwd) * (6.29 / 35.31467) * 0.5 * DRsBoR) /
        (leftCell.dx);
    cell.DTransDxL =
        ((1 - betL) * (flue.rDgD) * flue.Deng * kAirDensityAtStandardConditions *
         (1. - fwe) * rsL * (6.29 / 35.31467) / boL) /
        (rhol0 * leftCell.dx);
    cell.DtransDxLinear =
        cell.DtransDxLinear +
        acop * leftCell.QL *
            ((1 - betL) * (flue.rDgD) * flue.Deng * kAirDensityAtStandardConditions *
             (1. - fwe) * (6.29 / 35.31467) *
             (DRsBoL * leftCell.dpresaux)) /
            (leftCell.dx) -
        acop * leftCell.QL *
            ((1 - betL) * (flue.rDgD) * flue.Deng * kAirDensityAtStandardConditions *
             (1. - fwe) * (6.29 / 35.31467) *
             (DRsBoL * leftCell.presaux)) /
            (leftCell.dx);
    cell.DTransDxLp =
        acop * leftCell.QL *
        ((1 - betL) * (flue.rDgD) * flue.Deng * kAirDensityAtStandardConditions *
         (1. - fwe) * (6.29 / 35.31467) * 0.5 * DRsBoL) /
        (leftCell.dx);
    cell.DTransDt1 =
        -ativa * ((1. - fwC) * A1 *
                             (leftCell.flui.rDgD) *
                             leftCell.flui.Deng * kAirDensityAtStandardConditions * rsM *
                             (6.29 / 35.31467) / boM);
    cell.DTransDt0 = -cell.DTransDt1;

    leftCell.CoefDTR =
        -((1. - leftCell.bet) * (1. - fwC) * A1 *
          (leftCell.flui.rDgD) *
          leftCell.flui.Deng * kAirDensityAtStandardConditions * rsM *
          (6.29 / 35.31467) / boM);
    leftCell.CoefDTL = -leftCell.CoefDTR;
    leftCell.coefTransBet =
        ((1. - fwC) * A1 * (leftCell.flui.rDgD) *
         leftCell.flui.Deng * kAirDensityAtStandardConditions * rsM *
         (6.29 / 35.31467) / boM);

    cell.transmassL -=
        ativa * ((1. - leftCell.bet) * (1. - leftCell.alf) * (1. - fwC) * A1 * (leftCell.flui.rDgD) * leftCell.flui.Deng * kAirDensityAtStandardConditions * rsM * (6.29 / 35.31467) / boM) /
        leftCell.dt;
    cell.transmassL +=
        ativa * ((1. - leftCell.betini) * (1. - leftCell.alfini) * (1. - fwC) * A1 * (leftCell.flui.rDgD) * leftCell.flui.Deng * kAirDensityAtStandardConditions * rsM * (6.29 / 35.31467) / boM) /
        leftCell.dt;
}

void updateDistributedMassTransferCell(
    const ThermalState &state, const ThermalDependencies &dependencies, int cellIndex, MassTransferFaceState &previousFace) {
    Cel &cell = state.celula[cellIndex];
    Cel &leftCell = state.celula[cellIndex - 1];
    Cel &rightCell = state.celula[cellIndex + 1];
    sources::renewSourceTerms(dependencies.sources, cellIndex);

    if (cellIndex < state.ncel) {
        rightCell.fontemassLLini = cell.fontemassLR;
        rightCell.fontemassCLini = cell.fontemassCR;
        rightCell.fontemassGLini = cell.fontemassGR;
        rightCell.fontemassLL = cell.fontemassLR;
        rightCell.fontemassCL = cell.fontemassCR;
        rightCell.fontemassGL = cell.fontemassGR;
    }
    double meanTemperature = leftCell.temp;
    if (cell.VTemper < 0.)
        meanTemperature = cell.temp;

    double leftAbsoluteSuperficialVelocity = (fabs(leftCell.QG) + fabs(leftCell.QL)) / leftCell.duto.area;

    ProFlu leftCellLeftFaceFluid;
    ProFlu leftFaceFluid;
    DistributedMassTransferProperties properties =
        prepareDistributedMassTransferProperties(
            state, cellIndex, meanTemperature, leftCellLeftFaceFluid, leftFaceFluid);
    double leftCellWaterCut = properties.fwC;

    double mixtureLiquidDensity = properties.rhol;
    double leftFaceOilVolumeFactor = properties.boR;
    double leftFaceSolutionGasRatio = properties.rsR;
    double leftFaceSolutionGasPressureDerivative =
        properties.DRsBoR;
    double leftCellSolutionGasPressureDerivative = properties.DRsBoM;
    double leftCellSolutionGasTemperatureDerivative =
        properties.DRsBoMT;
    DistributedMassTransferCoefficients coefficients =
        updateDistributedMassTransferDerivatives(
            state, cellIndex, leftCellWaterCut, leftFaceFluid, leftCellSolutionGasPressureDerivative, leftCellSolutionGasTemperatureDerivative);

    applyDistributedMassTransferModel(
        state, cellIndex, leftAbsoluteSuperficialVelocity, leftCellLeftFaceFluid, leftFaceFluid, properties,
        coefficients, previousFace);
    finalizeDistributedMassTransferFace(state, cellIndex, properties, coefficients);

    previousFace.liquidDensity = mixtureLiquidDensity;
    previousFace.oilVolumeFactor = leftFaceOilVolumeFactor;
    previousFace.solutionGasRatio = leftFaceSolutionGasRatio;
    previousFace.solutionGasPressureDerivative = leftFaceSolutionGasPressureDerivative;
}

void finalizeDistributedMassTransferFace(
    const ThermalState &state, int i, const DistributedMassTransferProperties &properties,
    const DistributedMassTransferCoefficients &coefficients) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    const double betI = properties.betI;
    const double rg = properties.rg;
    const double liquidDensity = properties.rl;
    const double A1 = coefficients.A1;
    if (leftCell.TMModel == -2) {
        double veltit;
        if (cell.alfL > (*state.vg1dSP).localtiny && betI < (1. - (*state.vg1dSP).localtiny))
            veltit = (cell.QG * rg + cell.QL * (1. - betI) * liquidDensity) / (A1 * (cell.alfL * rg + (1. - cell.alfL) * (1. - betI) * liquidDensity));
        else
            veltit = 0.;
        double tit = leftCell.flui.FracMassHidra(leftCell.pres, leftCell.temp);
        double raz = kDerivativePerturbationFactor;
        double dtit = (tit - leftCell.flui.FracMassHidra(leftCell.pres * raz, leftCell.temp)) / ((1 - raz) * leftCell.pres);
        double dpres;
        dpres = (cell.presaux - leftCell.presaux) / cell.dxL;
        cell.transmassL = leftCell.transmassR = 1 * (cell.alfL * rg + (1. - cell.alfL) * (1. - betI) * liquidDensity) * veltit * (dpres * dtit) * A1;

        cell.DTransDxR = 0.;
        cell.DTransDxL = 0.;
        cell.DTransDt1 = 0.;
        cell.DTransDt0 = 0.;
        if (state.arq.desligaDeriTransMassDTemp == 1) {
            leftCell.DTransDtT = 0;
            cell.DTransDtTL = 0.;
        }
        leftCell.CoefDTR = 0.;
        leftCell.CoefDTL = 0.;
        leftCell.coefTransBet = 0.;
    }
    if (leftCell.TMModel == 3) {
        cell.transmassL = leftCell.transmassR = 0.;
        clearMassTransferDerivatives(state, i);
    }
    if (leftCell.transmassR > 0 && (cell.alfL > (1. - (*state.vg1dSP).localtiny) || cell.betL > (1. - (*state.vg1dSP).localtiny))) {
        cell.transmassL = leftCell.transmassR = -(*state.vg1dSP).localtiny;
        clearMassTransferDerivatives(state, i);
    }
    if (leftCell.transmassR < 0 && cell.alfL < (*state.vg1dSP).localtiny) {
        cell.transmassL = leftCell.transmassR = (*state.vg1dSP).localtiny;
        clearMassTransferDerivatives(state, i);
    }
}

void applyInteriorDriftPartition(
    const ThermalState &state, const ThermalDependencies &dependencies, int i, double ugs,
    double uls, double gasDensity, double rl, double amed, int vexpl) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    double c0;
    double ud;
    const double alfmed = ugs < 0 ? cell.alfPigE : leftCell.alfPigD;
    cell.alfI = alfmed;
    const double dmed = cell.MC >= 0 ? cell.dutoL.a : cell.duto.a;
    if (fabs(cell.QG / (0.25 * std::numbers::pi * dmed * dmed * alfmed)) > 100. ||
        fabs(cell.QL / (0.25 * std::numbers::pi * dmed * dmed * (1. - alfmed))) > 100. || vexpl == 1) {
        c0 = 1.;
        ud = 0.;
    } else
        driftflux::coefficient::instantaneous(dependencies.closure, i, c0, ud);
    cell.c0 = c0;
    cell.ud = ud;
    if (i == state.ncel) {
        double num = (1. - alfmed * c0);
        double den = 1 + c0 * alfmed * ((gasDensity / rl) - 1.);
        if (fabs(den) > 1e-15) {
            cell.term1 = num / den;
            cell.term2 = (-amed * alfmed * gasDensity * ud) / den;
        } else {
            cell.term1 = alfmed < 0.5 ? 1. : 0.;
            cell.term2 = 0.;
        }
        double jlTeste0 = (ugs - alfmed * ud) / (alfmed * c0) - ugs;
        double jlTeste = (ugs + uls) * (1. - c0 * alfmed) - alfmed * ud;
        if ((jlTeste > 0. || jlTeste0 > 0.) && leftCell.alfPigD > 1 - 1e-15) {
            cell.term1 = 0.;
            cell.term2 = 0.;
            cell.alfI = 1.;
        }
        if ((jlTeste < 0. || jlTeste0 < 0.) && cell.alfPigE > 1 - 1e-15) {
            cell.term1 = 0.;
            cell.term2 = 0.;
            cell.alfI = 1.;
        }
        if (leftCell.acsr.tipo == kAccessoryChoke && leftCell.acsr.chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * leftCell.duto.area) {
            cell.term1 = 0.;
            cell.term2 = 0.;
            cell.alfI = 1.;
        }
    }
}

void finalizeFlowPartitionCell(
    const ThermalState &state, int cellIndex, int parada,
    const Vcr<int> &bif, const Vcr<int> &valv) {
    Cel &cell = state.celula[cellIndex];
    Cel &leftCell = state.celula[cellIndex - 1];
    if (bif[cellIndex] == 1 && valv[cellIndex] == 1) {
        double betI;
        double rl;

        if (cell.QL < 0.) {
            betI = cell.betPigE;
            rl = (1 - betI) * cell.rpCi + betI * cell.rcCi;
        } else {
            betI = leftCell.betPigD;
            rl = (1 - betI) * leftCell.rpCi + betI * leftCell.rcCi;
        }

        const UpstreamFaceBasis upstream = upstreamFaceBasisOf(state, cellIndex);
        const double rg = upstream.gasDensity;
        const double amed = upstream.amed;
        double ugs = cell.QG / (amed);
        double uls = cell.QL / (amed);

        double alfmed;
        alfmed = leftCell.alfPigD;
        if (ugs < 0)
            alfmed = cell.alfPigE;
        double num = (1. - alfmed * cell.c0);
        double den = 1 + cell.c0 * alfmed * ((rg / rl) - 1.);
        if (fabs(den) > 1e-15) {
            cell.term1 = num / den;
            cell.term2 = (-amed * alfmed * rg * cell.ud) / den;
        } else {
            cell.term1 = alfmed < 0.5 ? 1. : 0.;
            cell.term2 = 0.;
        }
        double jlTeste0;
        if (alfmed > 1e-15)
            jlTeste0 = (ugs - alfmed * cell.ud) / (alfmed * cell.c0) - ugs;
        else
            jlTeste0 = uls;
        double jlTeste = (ugs + uls) * (1. - cell.c0 * alfmed) - alfmed * cell.ud;
        double MLTeste = cell.term1 * cell.MC + cell.term2;
        double MGTeste = (1 - cell.term1) * cell.MC - cell.term2;
        if ((jlTeste > 0. || jlTeste0 > 0.) && leftCell.alfPigD > 1 - 1e-15) {
            cell.term1 = 0.;
            cell.term2 = 0.;
            cell.alfI = 1.;
        }
        if ((jlTeste < 0. || jlTeste0 < 0.) && cell.alfPigE > 1 - 1e-15) {
            cell.term1 = 0.;
            cell.term2 = 0.;
            cell.alfI = 1.;
        }
        if (leftCell.acsr.tipo == kAccessoryChoke && leftCell.acsr.chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * leftCell.duto.area) {
            cell.term1 = 0.;
            cell.term2 = 0.;
            cell.alfI = 1.;
        }
        if ((jlTeste < 0. || jlTeste0 < 0.) && ((fabs(leftCell.QG / (amed)) + fabs(leftCell.QL / (amed))) < 0.1) &&
            (parada == 1 && state.arq.modoSegrega == 1) && (cell.duto.teta > 0 && leftCell.duto.teta <= 0) &&
            (MLTeste > 0 && cell.term2 > 0) &&
            ((1. - cell.alfL) < (1. - cell.alf))) {
            cell.term2 = 0.;
        }
        if (cell.duto.teta > 0 && MGTeste < 0 && ((parada == 1 && state.arq.modoSegrega == 1)) && cell.alfPigE > 1 - 1e-15) {
            cell.term1 = 0.;
            cell.term2 = 0.;
            cell.alfI = 1.;
        }
    }
}


double temperatureInterfacialWorkOf(const ThermalState &state, int cellIndex,
                                    const TemperatureBalance &balance) {
    const Cel &cell = state.celula[cellIndex];
    const bool positiveGasFlow = balance.ugsmed > 0.;
    const double fraction = positiveGasFlow ? cell.alf : cell.alfR;
    const double leftFraction = positiveGasFlow ? cell.alfL : cell.alf;
    double slipVelocity = balance.ulsmed;
    if (fraction > state.vg1dSP->localtiny && fraction < 1. - state.vg1dSP->localtiny)
        slipVelocity = balance.ugsmed / fraction -
                       balance.ulsmed / (1. - fraction);
    else if (fraction > state.vg1dSP->localtiny)
        slipVelocity = balance.ugsmed;
    return balance.area * cell.pres * units::kPascalPerKgfPerCm2 *
           slipVelocity * (fraction - leftFraction) / cell.dx;
}

double explicitTemperatureCandidate(const ThermalState &state, int i, TemperatureBalance &balance) {
    const Cel &cell = state.celula[i];
    double pressureGradient = temperaturePressureGradientOf(state, i, balance);
    const double temperatureGradient = temperatureSpatialGradientOf(state, i, balance, pressureGradient);
    const double kineticTerm = computeKineticTemperatureTerm(state, i, balance);
    const auto source = computeTemperatureSourceTerms(state, i, balance.dx);
    const double latentHeat = computeTemperatureLatentHeatTerm(state, i);
    const double interfacialWork = temperatureInterfacialWorkOf(state, i, balance);
    const double leftThermalPower = i > 0 ? state.celula[i - 1].acsr.potTermo : 0.;
    return ((balance.coefTempo / cell.dt) * cell.temp -
            (-balance.coefPresTempo * (cell.pres - cell.presini) * units::kPascalPerKgfPerCm2 / cell.dt) +
            cell.dTdLCor * (-balance.temperatureSpatialCoefficient * temperatureGradient +
                balance.coefdxP * pressureGradient - kineticTerm -
                (balance.hidro - 0. * interfacialWork) +
                (leftThermalPower + cell.fonteCal) / balance.dxmed +
                source.fontemassL + source.fontemassG + balance.fluxcal - latentHeat) -
            (balance.rc - balance.rp) * (1. - balance.alfmed) * cell.pres * units::kPascalPerKgfPerCm2 *
                balance.area * (cell.bet - cell.betini) / (balance.rhol * cell.dt)) /
           (balance.coefTempo / cell.dt);
}

void advanceExplicitCellTemperature(const ThermalState &state, int cellIndex, TemperatureBalance &balance) {
    Cel &cell = state.celula[cellIndex];
    const double candidate = explicitTemperatureCandidate(state, cellIndex, balance);
    const double minimumTemperature = state.arq.usaTabela == 1
                                          ? state.arq.tabent.tmin + 1.
                                          : kMinimumTemperatureCelsius;
    cell.temp = detail::limitExplicitTemperature(cell.tempini, candidate, cell.dt,
        cell.VTemper, balance.JmixRef, minimumTemperature);
}

void computeCellTemperature(const ThermalState &state, int cellIndex, int modoPerm) {
    Cel &cell = state.celula[cellIndex];
    if (state.thermalSourceDisabled != 0) {
        cell.temp = cell.calor.Textern1;
        return;
    }
    const auto transport = temperatureTransportOf(state, cellIndex);
    auto balance = prepareTemperatureBalance(state, cellIndex, modoPerm, transport);
    cell.VTemper = balance.temperatureSpatialCoefficient / balance.coefTempo;
    if ((cellIndex == 0 && cell.VTemper < 0.) ||
        (cellIndex > 0 && (cellIndex < state.ncel || cell.VTemper >= 0.)) ||
        (cellIndex == state.ncel && (state.masChkSup == 1 || state.arq.chkv == 1)))
        advanceExplicitCellTemperature(state, cellIndex, balance);
    else if (cellIndex == state.ncel)
        cell.temp = state.vg1dSP->chaverede == 0 || state.noextremo == 1 || state.vg1dSP->chaveRedeParalela == 1
                        ? cell.calor.Textern1 : state.tGSup;
}

} // namespace

double interpolateLatentHeat(const ThermalState &state, double pres, double temp) {
    const int ndiv = state.arq.tabent.npont - 1;
    if (pres < state.latentHeatTable[1][0] || pres >= state.latentHeatTable[ndiv + 1][0] || temp < state.latentHeatTable[0][1] || temp >= state.latentHeatTable[0][ndiv + 1])
        return 0.;

    const int ipres = bracketingIndex(
        pres, ndiv,
        [&](int index) { return state.latentHeatTable[index][0]; }, 0);
    const int itemp = bracketingIndex(
        temp, ndiv,
        [&](int index) { return state.latentHeatTable[0][index]; }, -1);
    double razpres = (state.latentHeatTable[ipres][0] - pres) / (state.latentHeatTable[ipres][0] - state.latentHeatTable[ipres + 1][0]);
    double raztemp = (state.latentHeatTable[0][itemp] - temp) / (state.latentHeatTable[0][itemp] - state.latentHeatTable[0][itemp + 1]);
    double latp1 = (1 - razpres) * (state.latentHeatTable[ipres][itemp]) + razpres * (state.latentHeatTable[ipres + 1][itemp]);
    double latp2 = (1 - razpres) * (state.latentHeatTable[ipres][itemp + 1]) + razpres * (state.latentHeatTable[ipres + 1][itemp + 1]);
    return (1 - raztemp) * latp1 + raztemp * latp2;
}

double computeMixtureEnthalpy(const ThermalState &state, int i) {
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    Cel &rightCell = state.celula[i + 1];

    double dx = cell.dx;
    double dia = cell.duto.a;
    double area = 0.25 * std::numbers::pi * dia * dia;
    double betmed = cell.bet;
    double alfmed0 = cell.alfini;
    double betmed0 = cell.betini;
    double pmed = cell.pres;
    double pmed0 = cell.presini;
    double tmed = cell.temp;
    double ugsL;
    double ulsL;
    double ugsR;
    double ulsR;

    ugsL = cell.QG / area;
    ulsL = cell.QL / area;
    ugsR = rightCell.QG / area;
    ulsR = rightCell.QL / area;

    double betL = cell.bet;
    double betR = cell.bet;
    if (ugsL > 0.)
        betL = leftCell.bet;
    if (ugsL < 0.)
        betL = rightCell.bet;

    double ugsmed = 0.5 * (ugsL + ugsR);
    double ulsmed = 0.5 * (ulsL + ulsR);

    double presL = cell.presaux;
    double presR = rightCell.presaux;
    if (accessoryImposesPressureJump(state, i)) {
        presR = cell.pres + (cell.pres - cell.presaux) * 0.5;
    }

    double tmedL = cell.tempL;
    if (cell.VTemper < 0.)
        tmedL = cell.temp;
    double tmedR = cell.temp;
    if (rightCell.VTemper < 0.)
        tmedR = cell.tempR;

    double rhog = cell.flui.MasEspGas(pmed0, tmed);
    double rhop = cell.flui.MasEspLiq(pmed0, tmed);
    double rhoc = cell.fluicol.MasEspFlu(pmed0, tmed);
    double rhog1 = cell.flui.MasEspGas(pmed, tmed);
    double rhop1 = cell.flui.MasEspLiq(pmed, tmed);
    double hg = cell.flui.EntalpGas(pmed0, tmed);
    double hp = cell.flui.EntalpLiq(pmed0, tmed);
    double hc = cell.fluicol.CalorLiq(pmed0, tmed) * tmed;

    double rhogL = cell.flui.MasEspGas(presL, tmedL);
    double rhopL = cell.flui.MasEspLiq(presL, tmedL);
    double rhocL = cell.fluicol.MasEspFlu(presL, tmedL);
    double hgL = cell.flui.EntalpGas(presL, tmedL);
    double hpL = cell.flui.EntalpLiq(presL, tmedL);
    double hcL = cell.fluicol.CalorLiq(presL, tmedL) * tmedL;

    double rhogR = cell.flui.MasEspGas(presR, tmedR);
    double rhopR = cell.flui.MasEspLiq(presR, tmedR);
    double rhocR = cell.fluicol.MasEspFlu(presR, tmedR);
    double hgR = cell.flui.EntalpGas(presR, tmedR);
    double hpR = cell.flui.EntalpLiq(presR, tmedR);
    double hcR = cell.fluicol.CalorLiq(presR, tmedR) * tmedR;

    double previousMixtureInternalEnergy = rhog * alfmed0 * (hg - pmed0 * units::kPascalPerKgfPerCm2 / rhog) + rhop * (1 - betmed0) * (1. - alfmed0) * (hp - pmed0 * units::kPascalPerKgfPerCm2 / rhop) +
                                           betmed0 * rhoc * (1. - alfmed0) * (hc - pmed0 * units::kPascalPerKgfPerCm2 / rhoc);
    double fluxHL = rhogL * ugsL * hgL + rhopL * (1. - betL) * ulsL * hpL + rhocL * betL * ulsL * hcL;
    double fluxHR = rhogR * ugsR * hgR + rhopR * (1. - betR) * ulsR * hpR + rhocR * betR * ulsR * hcR;
    double delFlux = (fluxHR - fluxHL) / dx;
    double hidro = (rhog1 * ugsmed + (1 - betmed) * ulsmed * rhop1 + betmed * ulsmed) * sin(cell.duto.teta) * kGravity;

    const SourceEnthalpy source = sourceEnthalpyOf(state, i);

    const double hgF = source.hgF;
    const double hlF = source.hlF;
    const double hcF = source.hcF;

    double fontemassL = 0;
    double fontemassG = 0;
    if (cell.fontemassLR > 0.)
        fontemassL = hlF * cell.fontemassLR / dx;
    if (cell.fontemassCR > 0.)
        fontemassL += hcF * cell.fontemassCR / dx;
    if (fontemassG > 0.)
        fontemassG = hgF * cell.fontemassGR / dx;

    return previousMixtureInternalEnergy - (delFlux + hidro - (fontemassG + fontemassL) / area) * cell.dt;
}

double interpolateMixtureEnergy(const ThermalState &state, int i, int jp0, int jt, double razp) {
    Cel &cell = state.celula[i];
    int jp1 = jp0 + 1;

    double pres0 = cell.flui.rhogF[jp0][0];
    double pres1 = cell.flui.rhogF[jp1][0];
    double temp = cell.flui.rhogF[0][jt];
    double alfmed = cell.alf;
    double betmed = cell.bet;

    double rhogp0 = cell.flui.rhogF[jp0][jt];
    double rhogp1 = cell.flui.rhogF[jp1][jt];
    double hgp0 = cell.flui.HgF[jp0][jt];
    double hgp1 = cell.flui.HgF[jp1][jt];

    double rholp0 = cell.flui.rholF[jp0][jt];
    double rholp1 = cell.flui.rholF[jp1][jt];
    double hlp0 = cell.flui.HlF[jp0][jt];
    double hlp1 = cell.flui.HlF[jp1][jt];

    double rhocp0 = cell.fluicol.MasEspFlu(pres0, temp);
    double rhocp1 = cell.fluicol.MasEspFlu(pres1, temp);
    double hlc0 = cell.fluicol.CalorLiq(pres0, temp) * temp;
    double hlc1 = cell.fluicol.CalorLiq(pres1, temp) * temp;

    double energ0 = alfmed * rhogp0 * (hgp0 - pres0 * units::kPascalPerKgfPerCm2 / rhogp0) +
                                (1 - alfmed) * (1 - betmed) * rholp0 * (hlp0 - pres0 * units::kPascalPerKgfPerCm2 / rholp0) +
                                (1 - alfmed) * (betmed)*rhocp0 * (hlc0 - pres0 * units::kPascalPerKgfPerCm2 / rhocp0);

    double energ1 = alfmed * rhogp1 * (hgp1 - pres1 * units::kPascalPerKgfPerCm2 / rhogp0) +
                                (1 - alfmed) * (1 - betmed) * rholp1 * (hlp1 - pres1 * units::kPascalPerKgfPerCm2 / rholp1) +
                                (1 - alfmed) * (betmed)*rhocp1 * (hlc1 - pres1 * units::kPascalPerKgfPerCm2 / rhocp1);

    return razp * energ0 + (1. - razp) * energ1;
}

void updateTemperatureFromEnthalpy(const ThermalState &state, int i) {
    Cel &cell = state.celula[i];
    double pres = cell.pres;
    double **Var = cell.flui.rholF;

    int ndiv = cell.flui.npontos - 1;
    if (pres < Var[1][0] || pres >= Var[ndiv + 1][0]) {
        cout << "pressure outside the table bounds";
    }

    const int ipres = bracketingIndex(
        pres, ndiv,
        [&](int index) { return Var[index][0]; }, 0);

    double razpres = 1. - (Var[ipres][0] - pres) / (Var[ipres][0] - Var[ipres + 1][0]);

    double energint = computeMixtureEnthalpy(state, i);
    int j = 1;
    double val1 = -1;
    double val2 = 0;
    while (j < ndiv + 1 || (energint >= val1 && energint <= val2) || (energint <= val1 && energint >= val2)) {
        val1 = interpolateMixtureEnergy(state, i, ipres, j, razpres);
        val2 = interpolateMixtureEnergy(state, i, ipres, j + 1, razpres);
        j++;
    }
    double raztemp = 1. - (val1 - energint) / (val1 - val2);
    cell.temp = Var[0][j] * raztemp + (1. - raztemp) * Var[0][j + 1];

    if (cell.temp < kMinimumTemperatureCelsius)
        cell.temp = kMinimumTemperatureCelsius;
    if (cell.temp > kMaximumTemperatureCelsius)
        cell.temp = kMaximumTemperatureCelsius;
}

void computeTemperature(const ThermalState &state, int cellIndex, double, int modoPerm) {
    computeCellTemperature(state, cellIndex, modoPerm);
}

void computeThermalMassTransfer(const ThermalState &state, int i) {
    SimulationContext &globals = *state.vg1dSP;
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    Cel &rightCell = state.celula[i + 1];
    const bool hasRightCell = i < state.ncel;

    double dx = cell.dx;
    double dxmed = 0.5 * (cell.dx + leftCell.dx);
    double dia = cell.duto.a;
    double area = 0.25 * std::numbers::pi * dia * dia;
    double alfmed = cell.alf;
    double betmed = cell.bet;
    double ugsmed;

    if (cell.alf > globals.localtiny)
        ugsmed = cell.QG / area;
    else {
        ugsmed = 0.;
    }
    double ulsmed;
    if (cell.alf < 1. - globals.localtiny)
        ulsmed = cell.QL / area;
    else {
        ulsmed = 0.;
    }
    double rp = cell.flui.MasEspLiq(cell.pres, cell.temp);
    double rc = cell.fluicol.MasEspFlu(cell.pres, cell.temp);
    double rhol = (1. - betmed) * rp + betmed * rc;
    double rhog = cell.flui.MasEspGas(cell.pres, cell.temp);
    double cpl = (1. - betmed) * cell.flui.CalorLiq(cell.pres, cell.temp) + betmed * cell.fluicol.CalorLiq(cell.pres, cell.temp);
    double cvl = cpl;
    double cpg = cell.flui.CalorGas(cell.pres, cell.temp);
    double cvg = cell.flui.CalorGasVolMod(cell.pres, cell.temp);
    double jtl = (1. - betmed) * cell.flui.JTL(cell.pres, cell.temp) - betmed / rc;
    double jtg = cell.flui.JTG(cell.pres, cell.temp);
    double hidro = (rhol * ulsmed + rhog * ugsmed) * area * kGravity * sin(cell.duto.teta);

    cell.calor.Tint = cell.temp;
    cell.calor.Vint = ugsmed + ulsmed;
    cell.calor.dt = cell.dt;
    double condliq = (1. - betmed) * cell.flui.CondLiq(cell.pres, cell.temp) + betmed * cell.fluicol.CondLiq(cell.pres, cell.temp);
    cell.calor.kint = condliq * (1 - alfmed) + cell.flui.CondGas(cell.pres, cell.temp) * alfmed;
    cell.calor.cpint = cpl * (1 - alfmed) + cpg * alfmed;
    cell.calor.rhoint = rhol * (1 - alfmed) + rhog * alfmed;
    double viscliq = (1. - betmed) * cell.flui.ViscOleo(cell.pres, cell.temp) + betmed * cell.fluicol.VisFlu(cell.pres, cell.temp);
    cell.calor.viscint = viscliq * (1 - alfmed) * units::kPascalSecondPerCentipoise + cell.flui.ViscGas(cell.pres, cell.temp) * alfmed * units::kPascalSecondPerCentipoise;
    double fluxcal = cell.calor.transtrans();

    double coefTempo = (rhol * (1 - alfmed) * cvl + rhog * alfmed * cvg) * area;
    double coefPresTempo;
    coefPresTempo = -cell.flui.CalorGasPresMod(cell.pres, cell.temp) * (rhog * alfmed * area);
    double coefdxT = (rhol * ulsmed * cpl + rhog * ugsmed * cpg) * area;
    double coefdxP = (rhol * ulsmed * jtl + rhog * ugsmed * jtg) * area;
    double dpdx;
    if (hasRightCell)
        dpdx = 2. * (rightCell.presaux - cell.pres) * units::kPascalPerKgfPerCm2 / cell.dx;
    else
        dpdx = 2. * (cell.pres - cell.presaux) * units::kPascalPerKgfPerCm2 / cell.dx;
    if (cell.acsr.tipo == kAccessoryChoke && cell.acsr.chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * cell.duto.area)
        dpdx = 2. * (cell.pres - cell.presaux) * units::kPascalPerKgfPerCm2 / cell.dx;
    cell.VTemper = coefdxT / coefTempo;
    double dtdx = (cell.temp - leftCell.temp) / dxmed;
    if (hasRightCell)
        if (cell.VTemper < 0)
            dtdx = (rightCell.temp - cell.temp) / (0.5 * (rightCell.dx + cell.dx));
    if (cell.acsr.tipo == kAccessoryChoke && cell.acsr.chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * cell.duto.area && cell.VTemper <= 0)
        dtdx = 0.;
    if (leftCell.acsr.tipo == kAccessoryChoke && leftCell.acsr.chk.AreaGarg <= (1e-3 + state.arq.master1.razareaativ) * leftCell.duto.area && cell.VTemper >= 0)
        dtdx = 0.;
    if ((i == 1 && cell.VTemper <= 0) || (i == state.ncel && cell.VTemper <= 0))
        dtdx = 0.;
    if (cell.acsr.tipo == kAccessoryPump && cell.acsr.bcs.freqnova > 1.) {
        dpdx = 0.;
    }
    if (cell.acsr.tipo == kAccessoryVolumetricPump && cell.acsr.bvol.freq > 1.) {
        dpdx = (cell.pres - leftCell.pres) * units::kPascalPerKgfPerCm2 / dxmed;
    }
    if (cell.acsr.tipo == kAccessoryMultiPump && cell.acsr.multibcs.freqnova > 1.) {
        dpdx = 0.;
    }

    const double cinetico = computeThermalMassTransferKineticTerm(
        state, i, ugsmed, ulsmed);

    TemperatureSourceTerms sourceTerms =
        computeThermalMassTransferSourceTerms(state, i, dx);

    double latente;
    if (state.CalcLat > 0 && state.arq.flashCompleto == 0) {
        latente = interpolateLatentHeat(state, cell.pres, cell.temp);
    } else if (state.arq.flashCompleto == 1)
        latente = (cell.flui.EntalpGas(cell.pres, cell.temp) -
                          cell.flui.EntalpLiq(cell.pres, cell.temp));
    else
        latente = 0;

    double alfinter;
    double alfinterL;
    if (ugsmed > 0) {
        alfinter = cell.alf;
        alfinterL = cell.alfL;
    } else {
        alfinter = cell.alfR;
        alfinterL = cell.alf;
    }
    double delvel;
    if (alfinter > globals.localtiny && alfinter < (1. - globals.localtiny))
        delvel = ugsmed / alfinter - ulsmed / (1. - alfinter);
    else if (alfinter > globals.localtiny)
        delvel = ugsmed;
    else
        delvel = ulsmed;
    double verifica = area * cell.pres * units::kPascalPerKgfPerCm2 * delvel * (alfinter - alfinterL) / cell.dx;

    cell.FonteMudaFase = (-(coefTempo / cell.dt) * (cell.temp - cell.tempini) - (coefPresTempo * (cell.pres - cell.presini) * units::kPascalPerKgfPerCm2 / cell.dt) - coefdxT * dtdx + coefdxP * dpdx - cinetico - (hidro - 0. * verifica) + leftCell.acsr.potB / dxmed + sourceTerms.fontemassL + sourceTerms.fontemassG + fluxcal - (rc - rp) * (1 - alfmed) * cell.pres * units::kPascalPerKgfPerCm2 * area * (cell.bet - cell.betini) / (rhol * cell.dt));

    cell.FonteMudaFase /= latente;
}

void updateDistributedMassTransfer(const ThermalState &state, const ThermalDependencies &dependencies) {
    if (state.ncel < 0)
        return;

    MassTransferFaceState previousFace = initializeDistributedMassTransferInlet(state, dependencies, 0);
    for (int cellIndex = 1; cellIndex <= state.ncel; cellIndex++) {
        updateDistributedMassTransferCell(state, dependencies, cellIndex, previousFace);
    }
}

void advanceAxisymmetricThermalField(const ThermalState &state) {
    if (state.arq.pocoTermAxiSim != 1 || state.arq.nAxiSim <= 0)
        return;
    auto &solver = state.axisymmetricSolver;
    for (int index = 0; index < solver.dados->ncelPoco; index++) {
        const int i = state.arq.indAxiSim[index];
        TransCal &heatTransfer = state.arq.anulAxiSim == 0
                                     ? state.celula[i].calor
                                     : state.celulaG[i].calor;
        if (solver.dados->acopDirichlet == 0)
            solver.dados->tInt[index] = state.arq.anulAxiSim == 0
                                           ? state.celula[i].temp
                                           : state.celulaG[i].temp;
        else {
            const int lastLayer = heatTransfer.geom.ncamadas - 1;
            const int lastSubdivision = heatTransfer.ncamada[lastLayer];
            solver.dados->tInt[index] = heatTransfer.Tcamada[lastLayer][lastSubdivision];
        }
        heatTransfer.calcResGlobAxiSim();
        solver.dados->resGlob[index] = heatTransfer.resGlobAxiSim;
    }
    if (state.vg1dSP->lixo5 < 1e-15) {
        std::vector<double> initialTemperatures;
        for (int index = 0; index < solver.dados->ncelPoco; index++) {
            const int i = state.arq.indAxiSim[index];
            if (state.arq.anulAxiSim == 0)
                initialTemperatures.push_back(state.celula[i].calor.Tcamada[0][0]);
            else
                initialTemperatures.push_back(state.celulaG[i].calor.Tcamada[0][0]);
        }
        solver.inicializaTransientePoisson(initialTemperatures);
        for (int element = 0; element < solver.malha.nele; element++) {
            solver.malha.mlh2d[element].perm = 0;
            solver.malha.mlh2d[element].trans = 1;
        }
        for (int index = 0; index < solver.dados->ncelPoco; index++)
            solver.dados->tInt0[index] = solver.dados->tInt[index];
        solver.kontaTempo = 0;
    }
    if (state.vg1dSP->lixo5 < 1e-15) {
        for (int element = 0; element < solver.malha.nele; element++)
            solver.malha.mlh2d[element].calcGradGreen();
    }
    solver.transientePoisson(state.dt);
}

void restartAxisymmetricThermalField(const ThermalState &state) {
    if (state.arq.pocoTermAxiSim == 1 && state.arq.nAxiSim > 0) {
        state.axisymmetricSolver.FeiticoDoTempo();
        state.axisymmetricSolver.transientePoisson(state.dt);
    }
}

void finalizeAxisymmetricThermalField(const ThermalState &state, int branchIndex) {
    if (state.arq.pocoTermAxiSim == 1 && state.arq.nAxiSim > 0)
        state.axisymmetricSolver.finalizaPassoTransiente(state.dt, branchIndex);
}

void updateFlowPartitionTerms(const ThermalState &state, const ThermalDependencies &dependencies, int, int explicitMode) {

    Vcr<int> bifurcationFlags(state.ncel + 1, 0);
    Vcr<int> valveFlags(state.ncel + 1, 1);
    for (int cellIndex = 0; cellIndex <= state.ncel; cellIndex++) {
        Cel &cell = state.celula[cellIndex];
        cell.c0ini = cell.c0;
        cell.udini = cell.ud;
        if (cellIndex != 0 && cellIndex != state.ncel) {
            updateInteriorFlowPartitionCell(state, dependencies, cellIndex, bifurcationFlags, valveFlags, explicitMode);
        } else if (cellIndex == 0) {
            updateInletBoundaryFlowPartition(state, dependencies, cellIndex, bifurcationFlags, explicitMode);

        } else {
            updateOutletBoundaryFlowPartition(state, dependencies, cellIndex, bifurcationFlags, explicitMode);
        }
    }

    finalizeFlowPartitionTerms(state, bifurcationFlags, valveFlags);
}

void updateOutletFlowPartitionTerms(const ThermalState &state, const ThermalDependencies &dependencies) {

    int i = state.ncel;
    Cel &cell = state.celula[i];
    Cel &leftCell = state.celula[i - 1];
    const bool bufferedGasMassIsPositive = (cell.MCBuf - cell.MliqiniBuf) >= 0;

    double pmed = cell.presBuf;
    double tmed = leftCell.temp;
    if (cell.VTemper < 0.)
        tmed = state.tGSup;
    double betI;
    double rl;
    double tensup1;
    if (cell.MliqiniBuf < 0.) {
        betI = cell.betPigE;
        rl = (1 - betI) * cell.flui.MasEspLiq(pmed, tmed) + betI * cell.fluicol.MasEspFlu(pmed, tmed);
        tensup1 = (1 - betI) * cell.flui.TensSuper(pmed, tmed) + betI * cell.fluicol.TensSuper(pmed, tmed);
    } else {
        betI = leftCell.betPigD;
        rl = (1 - betI) * leftCell.flui.MasEspLiq(pmed, tmed) + betI * leftCell.fluicol.MasEspFlu(pmed, tmed);
        tensup1 = (1 - betI) * leftCell.flui.TensSuper(pmed, tmed) + betI * leftCell.fluicol.TensSuper(pmed, tmed);
    }
    double rg;
    double amed;
    if (bufferedGasMassIsPositive) {
        amed = cell.dutoL.area;
        rg = leftCell.flui.MasEspGas(pmed, tmed);
    } else {
        rg = cell.flui.MasEspGas(pmed, tmed);
        amed = cell.duto.area;
    }
    double ugs = (cell.MCBuf - cell.MliqiniBuf) / (rg * amed);
    double uls = (cell.MliqiniBuf) / (rl * amed);

    double ang = cell.duto.teta;
    if (i >= 2) {
        if (state.celula[i - 2].acsr.tipo == kAccessoryChoke && state.celula[i - 2].acsr.chk.AreaGarg <= (1e-3)) {
            if (bufferedGasMassIsPositive)
                ang = cell.duto.teta;
            else
                ang = cell.dutoR.teta;
        } else {
            if (bufferedGasMassIsPositive)
                ang = cell.dutoL.teta;
            else
                ang = cell.duto.teta;
        }
    }
    double sinal = 1.;
    if (ang < 0.)
        sinal = -1.;
    double xc0 = 2.;
    double ud = sinal * 0.0246 * cos(ang) + 1.606 * pow(kGravity * tensup1 * (rl - rg) / (rl * rl), 0.25) * sin(ang);

    double amedL = cell.dutoL.area;
    double razdxL = leftCell.dxL / (leftCell.dx + leftCell.dxL);
    double pmedL = leftCell.presaux;
    double tmedL = leftCell.temp * razdxL + leftCell.tempL * (1. - razdxL);
    double betIL;
    if (i < 2)
        betIL = leftCell.betL;
    else
        betIL = state.celula[i - 2].betPigD;
    if (leftCell.MliqiniBuf < 0.)
        betIL = leftCell.betPigE;
    double rgL = cell.flui.MasEspGas(pmedL, tmedL);
    double rlL = (1 - betIL) * cell.flui.MasEspLiq(pmedL, tmedL) + betIL * cell.fluicol.MasEspFlu(pmedL, tmedL);
    double ugs0 = (cell.MLBuf - cell.MliqiniLBuf) / (rgL * amedL);
    double uls0 = (cell.MliqiniLBuf) / (rlL * amedL);

    double amedR = cell.dutoR.area;
    double razdxR = cell.dxR / (cell.dxR + cell.dx);
    double pmedR = cell.presRBuf;
    double tmedR = cell.temp * razdxR + cell.tempR * (1. - razdxR);
    double betIR = cell.betPigD;
    if (cell.MliqiniRBuf < 0.) {
        if (i > state.ncel - 2)
            betIR = cell.betR;
        else
            betIR = state.celula[i + 1].betPigE;
    }
    double rgR = cell.flui.MasEspGas(pmedR, tmedR);
    double rlR = (1 - betIR) * cell.flui.MasEspLiq(pmedR, tmedR) + betIR * cell.fluicol.MasEspFlu(pmedR, tmedR);
    double ugs1 = (cell.MRBuf - cell.MliqiniRBuf) / (rgR * amedR);
    double uls1 = (cell.MliqiniRBuf) / (rlR * amedR);

    selectAndApplyBufferedOutletFlowRegime(
        state, dependencies, i, xc0, ud, ugs, uls, ugs0, uls0, ugs1, uls1,
        rg, rl, amed);
    cell.term1L = leftCell.term1;
    cell.term2L = leftCell.term2;
    leftCell.term1R = cell.term1;
    leftCell.term2R = cell.term2;
}

void updateInletFlowPartitionTerms(const ThermalState &state, const ThermalDependencies &dependencies) {

    int i = 0;
    Cel &cell = state.celula[i];

    double pmed;
    pmed = state.presE;

    double tmed;
    if (state.celula[0].MliqiniBuf < 0.)
        tmed = cell.temp;
    else
        tmed = state.tempE;

    double betI;
    double tensup1;
    double rg = state.celula[0].flui.MasEspGas(state.presE, state.tempE);
    double rl = state.celula[0].flui.MasEspLiq(state.presE, state.tempE);
    double rcis = state.celula[0].fluicol.MasEspFlu(state.presE, state.tempE);

    double rlmist = state.betaE * rcis + (1 - state.betaE) * rl;
    state.alfE = (-state.titE * rlmist / (state.titE * rg - rg - state.titE * rlmist)) / (state.celula[0].c0);

    if ((cell.MCBuf - state.celula[0].MliqiniBuf) * 0 + 1 * state.celula[0].MliqiniBuf < 0.) {
        betI = cell.betPigE;
        rl = (1 - betI) * cell.flui.MasEspLiq(pmed, tmed) + betI * cell.fluicol.MasEspFlu(pmed, tmed);
        tensup1 = (1 - betI) * cell.flui.TensSuper(pmed, tmed) + betI * cell.fluicol.TensSuper(pmed, tmed);
    } else {
        betI = state.betaE;
        rl = (1 - betI) * (*cell.fluiL).MasEspLiq(pmed, tmed) + betI * cell.fluicol.MasEspFlu(pmed, tmed);
        tensup1 = (1 - betI) * (*cell.fluiL).TensSuper(pmed, tmed) + betI * cell.fluicol.TensSuper(pmed, tmed);
    }
    double amed;
    if (cell.MCBuf - state.celula[0].MliqiniBuf >= 0) {
        amed = cell.dutoL.area;
        rg = (*cell.fluiL).MasEspGas(pmed, tmed);
    } else {
        rg = cell.flui.MasEspGas(pmed, tmed);
        amed = cell.duto.area;
    }
    double ugs = (cell.MCBuf - cell.MliqiniBuf) / (rg * amed);
    double uls = cell.MliqiniBuf / (rl * amed);

    double ang = cell.duto.teta;
    double sinal = 1.;
    if (ang < 0.)
        sinal = -1.;
    double xc0 = 2.;
    double ud = sinal * 0.0246 * cos(ang) + 1.606 * pow(kGravity * tensup1 * (rl - rg) / (rl * rl), 0.25) * sin(ang);

    double amedR = cell.dutoR.area;
    double razdxR = cell.dxR / (cell.dxR + cell.dx);
    double pmedR = cell.presRBuf * razdxR + cell.presBuf * (1. - razdxR);
    double tmedR = cell.temp * razdxR + cell.tempR * (1. - razdxR);
    double betIR = cell.betPigD;
    if (cell.QLR < 0.)
        betIR = state.celula[i + 1].betPigE;

    (void)cell.flui.MasEspGas(pmedR, tmedR);
    double rlR = (1 - betIR) * cell.flui.MasEspLiq(pmedR, tmedR) + betIR * cell.fluicol.MasEspFlu(pmedR, tmedR);
    double uls1 = (cell.MliqiniRBuf) / (rlR * amedR);

    selectAndApplyBufferedInletFlowRegime(
        state, dependencies, i, xc0, ud, ugs, uls, uls1, rg, rl,
        amed);
    state.celula[1].term1L = cell.term1;
    state.celula[1].term2L = cell.term2;
}

void prepareNonDimensionalHeatDiffusion(const ThermalState &state, int cellIndex) {
    Cel &cell = state.celula[cellIndex];
    const CellFlowBasis basis = cellFlowBasisOf(state, cellIndex);
    const double alfmed = basis.alfmed;
    const double betmed = basis.betmed;
    const double ugsmed = basis.ugsmed;
    const double ulsmed = basis.ulsmed;
    double rp = cell.rpC;
    double rc = cell.rcC;
    double rhol = (1. - betmed) * rp + betmed * rc;
    double rhog = cell.rgC;
    double cpl = (1. - betmed) * cell.flui.CalorLiq(cell.presini, cell.temp) + betmed * cell.fluicol.CalorLiq(cell.presini, cell.temp);
    double cpg = cell.flui.CalorGas(cell.presini, cell.temp);

    cell.calor.Tint = cell.temp;
    cell.calor.dtL = cellIndex > 0 ? cell.temp - state.celula[cellIndex - 1].tempini : 0.;
    cell.calor.Vint = ugsmed + ulsmed;
    cell.calor.dt = cell.dt;
    double condliq = (1. - betmed) * cell.flui.CondLiq(cell.presini, cell.temp) + betmed * cell.fluicol.CondLiq(cell.presini, cell.temp);
    cell.calor.kint = condliq * (1 - alfmed) + cell.flui.CondGas(cell.presini, cell.temp) * alfmed;
    cell.calor.cpint = cpl * (1 - alfmed) + cpg * alfmed;
    cell.calor.rhoint = rhol * (1 - alfmed) + rhog * alfmed;
    double viscliq = (1. - betmed) * cell.mipC + betmed * cell.micC;
    cell.calor.viscint = viscliq * (1 - alfmed) * units::kPascalSecondPerCentipoise + cell.migC * alfmed * units::kPascalSecondPerCentipoise;
    double dtemp = cell.temp * 0.01;
    if (fabs(cell.temp) < 1e-15)
        dtemp = 0.1;
    double rholdT = (1. - betmed) * cell.flui.MasEspLiq(cell.presini, cell.temp + dtemp) +
                                 betmed * cell.fluicol.MasEspFlu(cell.presini, cell.temp + dtemp) - rhol;
    double rhogdT = cell.flui.MasEspGas(cell.presini, cell.temp + dtemp) - rhog;
    cell.calor.betint = -(1 / cell.calor.rhoint) * (rholdT * (1 - alfmed) + rhogdT * alfmed) / (dtemp);
}

void advanceTransientEnergy(const ThermalState &state, const transient::TransientStepState &transientStep, int ciclo, int ciclomax) {
    prepareTransientOutletFlow(state);

    state.celula[0].tempini = state.celula[0].temp;
    state.celula[0].temp = state.arq.ConContEntrada > 0
                              ? state.tempE : state.temperatura;
    state.celula[0].dTdt = (state.celula[0].temp - state.celula[0].tempini) / state.dt;
    state.celula[0].dTdtL = state.celula[0].dTdt;
    state.celula[1].tempLini = state.celula[1].tempL;
    state.celula[1].tempL = state.celula[0].temp;
    for (int cellIndex = 1; cellIndex <= state.ncel; cellIndex++) {
        state.celula[cellIndex].tempini = state.celula[cellIndex].temp;
    }
    if (state.arq.modoDifus3D == 0) {
        refreshTemperatureField(state);
    } else if (state.arq.modoDifus3D == 1) {
        advanceCoupledThermalField(state, ciclo, ciclomax);
    }
    for (int cellIndex = 1; cellIndex <= state.ncel; cellIndex++) {
        Cel &cell = state.celula[cellIndex];
        Cel &leftCell = state.celula[cellIndex - 1];
        cell.dTdtL = leftCell.dTdt;
        if (cellIndex < state.ncel) {
            Cel &rightCell = state.celula[cellIndex + 1];
            rightCell.tempLini = rightCell.tempL;
            rightCell.tempL = cell.temp;
        }
        leftCell.tempRini = leftCell.tempR;
        leftCell.tempR = cell.temp;
    }
    if (ciclo < ciclomax) {
        for (int k = 0; k <= state.ncel; k++) {
            state.celula[k].FeiticoDoTempo();
        }
    } else if (state.arq.modoDifus3D == 1)
        state.poisson3D.renova();
    if (state.modeloCompleto == 0) {
        if (ciclo < ciclomax) {
            transient::solvePressureVolumeCoupling(transientStep, ciclo);
            transient::updateCells(transientStep, 0);
        }
    }
}

void advanceSteadyTemperature(const ThermalState &state, int i, int RK) {
    Cel &cell = state.celula[i];
    SimulationContext &globals = *state.vg1dSP;
    Cel &leftCell = state.celula[i - 1];
    double dx = 0.5 * (cell.dx + leftCell.dx);
    double dxmed = 0.5 * (cell.dx + leftCell.dx);
    double dTdLmed = (cell.dx * cell.dTdLCor + leftCell.dx * leftCell.dTdLCor) / (cell.dx + leftCell.dx);
    double dia = leftCell.duto.a;
    double area = 0.25 * std::numbers::pi * dia * dia;
    double alfmed;
    double betmed;
    double pmed;
    double tmed;
    if (RK == 0) {
        alfmed = leftCell.alf;
        betmed = leftCell.bet;
        pmed = leftCell.pres;
        tmed = leftCell.temp;
    } else {
        alfmed = cell.alf;
        betmed = cell.bet;
        pmed = cell.pres;
        tmed = cell.temp;
    }
    double ugsmed;
    ugsmed = cell.QG / area; // gas superficial velocity
    double ulsmed;
    ulsmed = cell.QL / area; // liquid superficial velocity
    double sinalJ = 1.;
    if (fabs(ugsmed + ulsmed) > 0.05 && state.thermalSourceDisabled == 0) { // Solve heat transport above 0.05 m/s when thermal sources are enabled;
        // at lower velocities the fluid temperature is taken as the ambient temperature
        sinalJ = (ugsmed + ulsmed) / fabs(ugsmed + ulsmed);
        double pmedi = cell.presaux + 0 * leftCell.acsr.dpB / units::kPascalPerKgfPerCm2;
        double tmedi;
        if (state.iterperm != 0 && state.arq.AceleraConvergPerm == 0) // temperature at the cell's left interface
            // case in which one iteration is considered to have been
            // done already, with the temperature of cell i known from the previous iteration;
            // this can hinder convergence when convergence acceleration is wanted
            // the temperature at the left boundary is taken as that of the left cell
            tmedi = (cell.dx * cell.temp + cell.dxL * cell.tempL) / (cell.dx + cell.dxL);
        else
            tmedi = leftCell.temp;
        double rp = leftCell.flui.MasEspLiq(pmed, tmed);
        double rc = leftCell.fluicol.MasEspFlu(pmed, tmed);
        double rhol = (1. - betmed) * rp + betmed * rc;
        double rhog = leftCell.flui.MasEspGas(pmed, tmed);
        double cpl = (1. - betmed) * leftCell.flui.CalorLiq(pmedi, tmedi) + betmed * leftCell.fluicol.CalorLiq(pmedi, tmedi);
        double cpg = leftCell.flui.CalorGas(pmedi, tmedi);
        // jtl = liquid Joule-Thomson coefficient x cp
        // jtg = gas Joule-Thomson coefficient x cp
        double jtl = (1. - betmed) * leftCell.flui.JTL(pmedi, tmedi) - betmed / rc;
        if (state.arq.pocinjec > 0 && state.arq.condpocinj.tipoFlui == 2) {
            jtl = -(1 + (tmedi + 273.14) * leftCell.fluicol.DrhoDtFlu(pmedi, tmedi) / rc) / rc;
        }
        double jtg = leftCell.flui.JTG(pmedi, tmedi);
        // potential energy:
        double hidro = (rhol * ulsmed + rhog * ugsmed) * area * kGravity * sin(leftCell.duto.teta);

        // internal tubing parameters for the heat exchange with the surroundings
        leftCell.calor.Tint = tmedi;
        leftCell.calor.Vint = fabs(ugsmed + ulsmed);
        double condliq = (1. - betmed) * leftCell.flui.CondLiq(pmedi, tmedi) + betmed * leftCell.fluicol.CondLiq(pmedi, tmedi);
        leftCell.calor.kint = condliq * (1 - alfmed) + leftCell.flui.CondGas(pmedi, tmedi) * alfmed;
        leftCell.calor.cpint = cpl * (1 - alfmed) + cpg * alfmed;
        leftCell.calor.rhoint = rhol * (1 - alfmed) + rhog * alfmed;
        double viscliq = (1. - betmed) * leftCell.flui.ViscOleo(pmedi, tmedi) + betmed * leftCell.fluicol.VisFlu(pmedi, tmedi);
        leftCell.calor.viscint = viscliq * (1 - alfmed) * units::kPascalSecondPerCentipoise + leftCell.flui.ViscGas(pmedi, tmedi) * alfmed * units::kPascalSecondPerCentipoise;

        double fluxcal;
        double annulusResistance = applySteadyAnnulusCoupling(
            state, i, pmedi, tmedi,
            cpg, rhog);
        leftCell.fluxcalmed = 0;
        if (state.productionNetworkHeatCoupled == 1 && (i - 1) >= state.PrimSecFimRedeP && (i - 1) <= state.PrimSecIniRedeP) {
            fluxcal = sinalJ * leftCell.calor.transperm(leftCell.resAcopRedeP);
        } else
            fluxcal = sinalJ * leftCell.calor.transperm(annulusResistance);
        leftCell.fluxcalmed = fluxcal; // heat flux in the tubing

        double coefdxT = (rhol * ulsmed * cpl + rhog * ugsmed * cpg) * area; // multiplying term
        // the derivative Dt/Dx
        double ulsmedTemp = ulsmed;
        if (globals.blackOilTemp == 1 && fabs(ulsmed) > 5)
            ulsmedTemp = 5 * ulsmed / ulsmed;
        double ugsmedTemp = ugsmed;
        if (globals.blackOilTemp == 1 && fabs(ugsmed) > 5)
            ugsmedTemp = 5 * ugsmed / fabs(ugsmed);
        double coefdxP = 1 * (rhol * ulsmedTemp * jtl + rhog * ugsmedTemp * jtg) * area; // multiplying term
        // the derivative Dp/Dx
        const double dpdx = 2. * (cell.presaux - leftCell.pres) * units::kPascalPerKgfPerCm2 / leftCell.dx;
        cell.VTemper = ulsmed; // transport velocity for subsequent thermal steps

        double cinetico = computeSteadyKineticTerm(
            state, i, ugsmed,
            ulsmed);

        TemperatureSourceTerms steadySources = computeSteadySourceTerms(
            state, i, pmed, tmed, dx);
        double fontemassG = steadySources.fontemassG;
        double fontemassL = steadySources.fontemassL;

        // latent heat effect, when requested
        double latente = computeSteadyLatentHeatTerm(state, i, pmed, tmed);

        if (fabs(coefdxT) > globals.localtiny) {
            // Energy terms for boundary work, potential and kinetic energy,
            // mass sources, latent heat, and shaft work.
            if (state.arq.latente == 0)
                latente = 0.;
            else if (state.arq.condlatente == 0 && latente < 0)
                latente = 0.;
            double parcenerg1 = dTdLmed * (coefdxP * dpdx - cinetico - (hidro) + (fontemassL + fontemassG) - latente + (leftCell.acsr.potTermo + leftCell.fonteCal) / dxmed) / coefdxT;
            // portion of energy related to heat exchange
            double parcenerg2 = dTdLmed * (fluxcal) / coefdxT;

            // Check whether heat transfer is too fast for the explicit temperature update.
            // If so, use additional substeps to prevent thermal instability.
            const SteadyTemperatureStep step{
                .pmed = pmed,
                .alfmed = alfmed,
                .betmed = betmed,
                .rhol = rhol,
                .rhog = rhog,
                .cpl = cpl,
                .cpg = cpg,
                .ugsmed = ugsmed,
                .ulsmed = ulsmed,
                .dxmed = dxmed,
                .dTdLmed = dTdLmed,
                .coefdxT = coefdxT,
                .resanul = annulusResistance,
                .sinalJ = sinalJ,
                .parcenerg1 = parcenerg1};
            advanceSteadyTemperatureSubsteps(state, i, step, parcenerg2);
        } else
            cell.temp = cell.calor.Textern1;
    } else { // case where the mixing speed is too low
        cell.temp = leftCell.calor.Textern1;
        if (state.arq.lingas == 1 && (i - 1 <= state.ColunaAnulaIni && i - 1 >= state.ColunaAnulaFim)) {
            int j = state.ColunaAnulaIni + state.AnulaColunaIni - (i - 1);
            leftCell.calor.Vextern1 = 100.;
            leftCell.calor.kextern1 = state.celulaG[j].calor.kint;
            leftCell.calor.cpextern1 = state.celulaG[j].calor.cpint;
            leftCell.calor.rhoextern1 = state.celulaG[j].calor.rhoint;
            leftCell.calor.viscextern1 = state.celulaG[j].calor.viscint;
            (void)leftCell.calor.transperm(0);
        }
    }
}

void advanceReverseSteadyTemperature(const ThermalState &state, int i, int RK) {
    Cel &cell = state.celula[i];
    SimulationContext &globals = *state.vg1dSP;
    Cel &rightCell = state.celula[i + 1];
    double dx = 0.5 * (cell.dx + rightCell.dx);
    double dxmed = 0.5 * (cell.dx + rightCell.dx);
    double dTdLmed = (cell.dx * cell.dTdLCor + rightCell.dx * rightCell.dTdLCor) / (cell.dx + rightCell.dx);
    double dia = rightCell.duto.a;
    double area = 0.25 * std::numbers::pi * dia * dia;
    double alfmed;
    double betmed;
    double pmed;
    double tmed;
    if (RK == 0) {
        alfmed = rightCell.alf;
        betmed = rightCell.bet;
        pmed = rightCell.pres;
        tmed = rightCell.temp;
    } else {
        alfmed = cell.alf;
        betmed = cell.bet;
        pmed = cell.pres;
        tmed = cell.temp;
    }
    double ugsmed;
    ugsmed = fabs(rightCell.QG) / area; // Superficial gas velocity
    double ulsmed;
    ulsmed = fabs(rightCell.QL) / area; // Superficial liquid velocity
    double sinalJ = 1.;
    if (fabs(ugsmed + ulsmed) > state.trocaTermicaLenta) {
        // Solve heat transport above the configured slow-transfer threshold.
        // Otherwise, assume the fluid temperature equals the ambient temperature.
        sinalJ = (ugsmed + ulsmed) / fabs(ugsmed + ulsmed);
        double pmedi = rightCell.presaux - cell.acsr.dpB / units::kPascalPerKgfPerCm2;
        double tmedi;
        if (state.iterperm != 0 && state.arq.AceleraConvergPerm == 0)
            // Use the previous-iteration temperature at the right interface.
            tmedi = (cell.dx * cell.temp + cell.dxR * cell.tempR) / (cell.dx + cell.dxR);
        else
            tmedi = rightCell.temp;
        double rp = rightCell.flui.MasEspLiq(pmed, tmed);
        double rc = rightCell.fluicol.MasEspFlu(pmed, tmed);
        double rhol = (1. - betmed) * rp + betmed * rc;
        double rhog = rightCell.flui.MasEspGas(pmed, tmed);
        double cpl = (1. - betmed) * rightCell.flui.CalorLiq(pmedi, tmedi) + betmed * rightCell.fluicol.CalorLiq(pmedi, tmedi);
        double cpg = rightCell.flui.CalorGas(pmedi, tmedi);
        // Liquid Joule-Thomson coefficient multiplied by cp.
        // Gas Joule-Thomson coefficient multiplied by cp.
        double jtl = (1. - betmed) * rightCell.flui.JTL(pmedi, tmedi) - betmed / rc;
        if (state.arq.pocinjec > 0 && state.arq.condpocinj.tipoFlui == 2) {
            jtl = -(1 + (tmedi + 273.14) * rightCell.fluicol.DrhoDtFlu(pmedi, tmedi) / rc) / rc;
        }
        double jtg = rightCell.flui.JTG(pmedi, tmedi);
        // potential energy:
        double hidro = -(rhol * ulsmed + rhog * ugsmed) * area * kGravity * sin(rightCell.duto.teta);

        // Definition of internal parameters in the piping to achieve heat exchange with the environment
        rightCell.calor.Tint = tmedi;
        rightCell.calor.Vint = fabs(ugsmed + ulsmed);
        double condliq = (1. - betmed) * rightCell.flui.CondLiq(pmedi, tmedi) + betmed * rightCell.fluicol.CondLiq(pmedi, tmedi);
        rightCell.calor.kint = condliq * (1 - alfmed) + rightCell.flui.CondGas(pmedi, tmedi) * alfmed;
        rightCell.calor.cpint = cpl * (1 - alfmed) + cpg * alfmed;
        rightCell.calor.rhoint = rhol * (1 - alfmed) + rhog * alfmed;
        double viscliq = (1. - betmed) * rightCell.flui.ViscOleo(pmedi, tmedi) + betmed * rightCell.fluicol.VisFlu(pmedi, tmedi);
        rightCell.calor.viscint = viscliq * (1 - alfmed) * units::kPascalSecondPerCentipoise + rightCell.flui.ViscGas(pmedi, tmedi) * alfmed * units::kPascalSecondPerCentipoise;

        double fluxcal;
        double resanul = applyReverseSteadyAnnulusCoupling(
            state, i, pmedi, tmedi,
            cpg, rhog);
        rightCell.fluxcalmed = 0;
        fluxcal = sinalJ * rightCell.calor.transperm(resanul);
        rightCell.fluxcalmed = fluxcal; // heat flux in the tubing

        double coefdxT = (rhol * ulsmed * cpl + rhog * ugsmed * cpg) * area; // multiplying term
        // the derivative Dt/Dx
        double coefdxP = 1. * (rhol * ulsmed * jtl + rhog * ugsmed * jtg) * area; // multiplying term
        // the derivative Dp/Dx
        double dpdx;
        if ((rightCell.acsr.tipo != kAccessoryPump || rightCell.acsr.bcs.freq < 1) && rightCell.acsr.tipo != 7)
            // without an ESP or a pressure increment, the pressure at the left boundary
            // and the pressure at the cell centre are used to compute Dp/Dx
            dpdx = 2. * (rightCell.presaux - rightCell.pres) * units::kPascalPerKgfPerCm2 / rightCell.dx;
        else {
            // with an ESP or a pressure increment, the pressure of the cell to the left
            // and the pressure at the cell centre are used to compute Dp/Dx
            dpdx = (pmedi - rightCell.pres) * 98600. / dx;
        }
        cell.VTemper = ulsmed; // transport velocity for subsequent thermal steps

        double cinetico = computeReverseSteadyKineticTerm(
            state, i, ugsmed,
            ulsmed);

        TemperatureSourceTerms reverseSources = computeReverseSteadySourceTerms(
            state, i, pmed, tmed, dx);
        double fontemassG = reverseSources.fontemassG;
        double fontemassL = reverseSources.fontemassL;

        // latent heat effect, when requested
        double latente = computeReverseSteadyLatentHeatTerm(state, i, pmed, tmed);

        if (fabs(coefdxT) > globals.localtiny) {
            // energy term from boundary work, potential energy,
            // kinetic energy, mass sources, latent heat and shaft work:
            double parcenerg1 = dTdLmed * (coefdxP * dpdx - cinetico - (hidro) + (fontemassL + fontemassG) - latente - rightCell.acsr.potBT / dxmed) / coefdxT;
            // energy term from the heat exchange
            double parcenerg2 = dTdLmed * (fluxcal) / coefdxT;

            // checks whether the heat exchange is happening too fast:
            // as the temperature advance is explicit, this can make the thermal calculation unstable;
            // if the heat exchange is found to be fast, the advance is
            // made in a larger number of steps from one cell to the next
            const SteadyTemperatureStep step{
                .pmed = pmed,
                .alfmed = alfmed,
                .betmed = betmed,
                .rhol = rhol,
                .rhog = rhog,
                .cpl = cpl,
                .cpg = cpg,
                .ugsmed = ugsmed,
                .ulsmed = ulsmed,
                .dxmed = dxmed,
                .dTdLmed = dTdLmed,
                .coefdxT = coefdxT,
                .resanul = resanul,
                .sinalJ = sinalJ,
                .parcenerg1 = parcenerg1};
            advanceReverseSteadyTemperatureSubsteps(state, i, step, parcenerg2);
        } else
            cell.temp = cell.calor.Textern1;
    } else { // case where the mixture velocity is very low
        cell.temp = rightCell.calor.Textern1;
        if (state.arq.lingas == 1 && (i + 1 <= state.ColunaAnulaIni && i + 1 >= state.ColunaAnulaFim)) {
            int j = state.ColunaAnulaIni + state.AnulaColunaIni - (i + 1);
            rightCell.calor.Vextern1 = 100.;
            rightCell.calor.kextern1 = state.celulaG[j].calor.kint;
            rightCell.calor.cpextern1 = state.celulaG[j].calor.cpint;
            rightCell.calor.rhoextern1 = state.celulaG[j].calor.rhoint;
            rightCell.calor.viscextern1 = state.celulaG[j].calor.viscint;
            (void)rightCell.calor.transperm(0);
        }
    }
}

void computeGasTemperature(const ThermalState &state, int cellIndex, double, int modoPerm) {
    const bool hasRightGasCell = cellIndex < state.ncelGas;

    if (state.thermalSourceDisabled == 0) {
        double dx = state.celulaG[cellIndex].dx0;
        double dxmed = 0.5 * (state.celulaG[cellIndex].dx0 + state.celulaG[cellIndex - 1].dx0);
        double area = state.celulaG[cellIndex].duto.area;
        double ugsmed;
        if (hasRightGasCell)
            ugsmed = state.celulaG[cellIndex].VGasR / state.celulaG[cellIndex].u1L;
        else {
            ugsmed = state.celulaG[cellIndex].VGasL / state.celulaG[cellIndex].u1L;
        }
        double rhog = state.celulaG[cellIndex].rg;
        double cpg = state.celulaG[cellIndex].flui.CalorGas(state.celulaG[cellIndex].presini, state.celulaG[cellIndex].tempini);
        double cvg = state.celulaG[cellIndex].flui.CalorGasVolMod(state.celulaG[cellIndex].presini, state.celulaG[cellIndex].tempini);
        double jtg = state.celulaG[cellIndex].flui.JTG(state.celulaG[cellIndex].presini, state.celulaG[cellIndex].tempini);
        double hidro = (rhog * ugsmed) * area * kGravity * sin(state.celulaG[cellIndex].duto.teta);

        state.celulaG[cellIndex].calor.Tint = state.celulaG[cellIndex].tempini;
        state.celulaG[cellIndex].calor.dtL = state.celulaG[cellIndex].tempini - state.celulaG[cellIndex - 1].tempini;
        state.celulaG[cellIndex].calor.Vint = ugsmed;
        state.celulaG[cellIndex].calor.dt = state.celulaG[cellIndex].dt;
        state.celulaG[cellIndex].calor.kint = state.celulaG[cellIndex].flui.CondGas(state.celulaG[cellIndex].presini, state.celulaG[cellIndex].tempini);
        state.celulaG[cellIndex].calor.cpint = cpg;
        state.celulaG[cellIndex].calor.rhoint = rhog;
        state.celulaG[cellIndex].calor.viscint = state.celulaG[cellIndex].flui.ViscGas(state.celulaG[cellIndex].presini, state.celulaG[cellIndex].tempini) * units::kPascalSecondPerCentipoise;
        double dtemp = state.celulaG[cellIndex].temp * 0.01;
        if (fabs(state.celulaG[cellIndex].temp) < 1e-15)
            dtemp = 0.1;
        double rhogdT = state.celulaG[cellIndex].flui.MasEspGas(state.celulaG[cellIndex].presini, state.celulaG[cellIndex].tempini + dtemp) - rhog;
        state.celulaG[cellIndex].calor.betint = -(1 / state.celulaG[cellIndex].calor.rhoint) * rhogdT / (dtemp);
        if ((state.arq.pocoTermAxiSim == 0 || state.arq.nAxiSim == 0 || state.arq.anulAxiSim == 0) || modoPerm != 0) {
            if (modoPerm == 0)
                state.celulaG[cellIndex].fluxcal = state.celulaG[cellIndex].calor.transtrans();
            else
                state.celulaG[cellIndex].fluxcal = state.celulaG[cellIndex].calor.transperm();
        } else if (state.arq.pocoTermAxiSim == 1 && state.arq.nAxiSim >= 1 && state.arq.anulAxiSim == 1 && modoPerm == 0) {
            state.celulaG[cellIndex].fluxcal = axisymmetricHeatFluxOf(
                state, cellIndex, state.celulaG[cellIndex].calor, true);
        }
        if (cellIndex >= state.AnulaColunaIni && cellIndex <= state.AnulaColunaFim && state.networkCoupled == 1) {
            int kconecte = cellIndex - state.AnulaColunaIni;
            int iconecte = state.ColunaAnulaIni - kconecte;
            state.celulaG[cellIndex].fluxcal -= state.celula[iconecte].calor.fluxFim;
        }

        double razdx;
        if (hasRightGasCell)
            razdx = dx / (dx + state.celulaG[cellIndex + 1].dx0);
        else
            razdx = dx / (dx + state.celulaG[cellIndex - 1].dx0);
        double coefTempo = rhog * cvg * area;
        double coefPresTempo = state.celulaG[cellIndex].flui.CalorGasPresMod(state.celulaG[cellIndex].presini, state.celulaG[cellIndex].tempini, state.celulaG[cellIndex].rg) *
                                         (rhog * area);

        double coefdxT = rhog * ugsmed * cpg * area;
        double coefdxP = rhog * ugsmed * jtg * area;
        double dpdx;
        if (hasRightGasCell)
            dpdx = 2. * (((1 - razdx) * state.celulaG[cellIndex + 1].presini + razdx * state.celulaG[cellIndex].presini) - state.celulaG[cellIndex].presini) * units::kPascalPerKgfPerCm2 / dx;
        else
            dpdx = 2. * (state.celulaG[cellIndex].presini - ((1 - razdx) * state.celulaG[cellIndex - 1].presini + razdx * state.celulaG[cellIndex].presini)) * units::kPascalPerKgfPerCm2 / dx;
        double dtdx = (state.celulaG[cellIndex].tempini - state.celulaG[cellIndex - 1].tempini) / dxmed;
        if (hasRightGasCell)
            if (ugsmed < 0)
                dtdx = (state.celulaG[cellIndex + 1].tempini - state.celulaG[cellIndex].tempini) / dxmed;
        if ((cellIndex == 1 && ugsmed <= 0) || (cellIndex == state.ncelGas && ugsmed <= 0))
            dtdx = 0.;

        double cinetico;
        double rhomix = rhog;
        double ugsmed0 = state.celulaG[cellIndex].VGasL / state.celulaG[cellIndex - 1].u1L;
        double deljmix = (ugsmed - ugsmed0) / dx;

        cinetico = rhomix * area * ugsmed * ugsmed * deljmix;

        double fontemassG = 0.;
        double fontemassL = 0.;

        const double fator = 1.;

        state.celulaG[cellIndex].temp = ((coefTempo / state.celulaG[cellIndex].dt) * state.celulaG[cellIndex].temp - (fator) * (coefPresTempo * (state.celulaG[cellIndex].pres - state.celulaG[cellIndex].presini) * units::kPascalPerKgfPerCm2 / state.celulaG[cellIndex].dt) + state.celulaG[cellIndex].dTdLCor * (-coefdxT * dtdx + coefdxP * dpdx - cinetico - hidro + fontemassL + fontemassG + state.celulaG[cellIndex].fluxcal)) / (coefTempo / state.celulaG[cellIndex].dt);

        if (state.celulaG[cellIndex].temp < kMinimumTemperatureCelsius)
            state.celulaG[cellIndex].temp = kMinimumTemperatureCelsius;
        if (state.celulaG[cellIndex].temp > kMaximumTemperatureCelsius)
            state.celulaG[cellIndex].temp = kMaximumTemperatureCelsius;

    } else {
        state.celulaG[cellIndex].temp = state.celulaG[cellIndex].calor.Textern1;
    }

    if (cellIndex > 0)
        state.celulaG[cellIndex - 1].tempR = state.celulaG[cellIndex].temp;
    if (hasRightGasCell)
        state.celulaG[cellIndex + 1].tempL = state.celulaG[cellIndex].temp;
}

void computeDischargeTemperature(const ThermalState &state, int i) {
    Cel &leftProductionCell = state.celula[i - 1];
    double dx0 = 0.5 * state.celulaG[i].dxL;
    double dx1 = 0.5 * state.celulaG[i].dx0;
    double RgasR = 0.;
    if (state.celulaG[i].razInter <= 0.5)
        RgasR = 2 * state.celulaG[i].razInter;
    double RgasL = 0.;
    if (state.celulaG[i - 1].razInter >= 0.5)
        RgasL = 2 * (state.celulaG[i - 1].razInter - 0.5);
    double LGasL = dx0 * RgasL;
    double LGasR = dx1 * RgasR;
    double LLiqL = dx0 - LGasL;
    double LLiqR = dx1 - LGasR;
    double LTotal = LLiqL + LLiqR + LGasL + LGasR;
    double pres;
    double temp;

    pres = state.celulaG[i - 1].pres;
    temp = state.celulaG[i - 1].temp;
    const double completionFluidDensity = state.celulaG[i].MasEspFlu(pres, temp);
    double mixtureDensity = ((LLiqL + LLiqR) * completionFluidDensity + (LGasL + LGasR) * state.celulaG[i].flui.MasEspGas(pres, temp)) / LTotal;

    double vel1 = state.celulaG[i].VGasL / (completionFluidDensity * state.celulaG[i - 1].duto.area);
    if (state.celulaG[i].razInter > (*state.vg1dSP).localtiny)
        vel1 = state.celulaG[i].VGasL / (state.celulaG[i].flui.MasEspGas(pres, temp) * state.celulaG[i - 1].duto.area);
    double cpl = ((LLiqL + LLiqR) * state.celulaG[i].CalorLiq(pres, temp) + (LGasL + LGasR) * state.celulaG[i].flui.CalorGas(pres, temp)) / LTotal;

    state.celulaG[i - 1].calor.Tint = temp;
    state.celulaG[i - 1].calor.Vint = vel1;
    double condliq = ((LLiqL + LLiqR) * state.celulaG[i - 1].CondLiq(pres, temp) + (LGasL + LGasR) * state.celulaG[i].flui.CondGas(pres, temp)) / LTotal;
    state.celulaG[i - 1].calor.kint = condliq;
    state.celulaG[i - 1].calor.cpint = cpl;
    leftProductionCell.calor.rhoint = mixtureDensity;
    double viscliq = (((LLiqL + LLiqR) * state.celulaG[i].VisFlu(pres, temp) + (LGasL + LGasR) * state.celulaG[i].flui.ViscGas(pres, temp)) * 1e-3) / LTotal;
    leftProductionCell.calor.viscint = viscliq;

    (void)leftProductionCell.calor.transtrans();

    state.celulaG[i - 1].tempR = state.celulaG[i].temp;
    state.celulaG[i].tempL = state.celulaG[i - 1].temp;
}

double computeGasLiftDischargeTemperature(const ThermalState &state, int igl) {
    int passo = floor((state.chokeVGL[igl].presEstag - state.chokeVGL[igl].presGarg) / 50) + 1;
    double deltaP = -(state.chokeVGL[igl].presEstag - state.chokeVGL[igl].presGarg) / passo;
    double PD0 = state.chokeVGL[igl].presEstag;
    double PD = state.chokeVGL[igl].presEstag + deltaP;
    double TD0 = state.chokeVGL[igl].tempEstag;
    double T1;
    for (int i = 0; i < passo; i++) {
        double cpg = state.chokeVGL[igl].flui.CalorGas(PD0, TD0);
        double DZDT = state.chokeVGL[igl].flui.DZDT(PD0, TD0);
        double tK = TD0 + 273.23;
        T1 = 1.0 / (1.0 / tK - ((286.998 / state.chokeVGL[igl].flui.Deng) * DZDT / cpg) * log((PD) / (PD0)));
        PD0 = PD;
        PD = PD - deltaP;
        TD0 = T1 - 273.23;
    }
    if (passo == 0) {
        double cpg = state.chokeVGL[igl].flui.CalorGas(PD0, TD0);
        double jtg = state.chokeVGL[igl].flui.JTG(PD0, TD0) / cpg;
        TD0 -= jtg * (state.chokeVGL[igl].presEstag - state.chokeVGL[igl].presGarg) * 98066.52;
    }
    return TD0;
}

void updateProductionTemperaturePeriphery(const ThermalState &state, int cellIndex) {
    Cel &cell = state.celula[cellIndex];
    if (cellIndex > 0)
        state.celula[cellIndex - 1].tempR = cell.temp;
    if (cellIndex < state.ncel)
        state.celula[cellIndex + 1].tempL = cell.temp;
    cell.tempini = cell.temp;
}

double surfaceChokeOutletTemperature(const ThermalState &state) {
    const Cel &saida = state.celula[state.ncel];
    const double mixtureMassFlow = state.celula[state.ncel - 1].MR;
    if (state.chokeSup.AreaGarg <= 1e-3 * state.celula[state.ncel - 1].duto.area ||
        saida.pres <= state.pGSup || fabs(mixtureMassFlow) <= 1e-15)
        return saida.temp;

    const double tit = fabs((mixtureMassFlow - state.celula[state.ncel - 1].MliqiniR) / mixtureMassFlow);
    const double bet = saida.bet;
    const double complementaryDensity = saida.fluicol.MasEspFlu(saida.pres, saida.temp);
    const double liquidSpecificHeat =
        (1. - bet) * saida.flui.CalorLiq(saida.pres, saida.temp) -
        bet * saida.fluicol.CalorLiq(saida.pres, saida.temp);
    const double jtlM =
        (1. - bet) * saida.flui.JTL(saida.pres, saida.temp) -
        bet / complementaryDensity;
    const double cpg = saida.flui.CalorGas(saida.pres, saida.temp);
    const double jtgM = saida.flui.JTG(saida.pres, saida.temp);
    return saida.temp + ((1. - tit) * jtlM / liquidSpecificHeat +
                          tit * jtgM / cpg) *
                             (state.pGSup - saida.pres) * 98066.52;
}

void computeOutletTemperature(const ThermalState &state) {

    if (state.arq.chokep.abertura[0] <= 0.6 && state.arq.chokep.abertura[0] > (*state.vg1dSP).localtiny && state.presfim < state.pGSup) {
        double masentrada = state.celula[state.ncel - 1].MR;
        double massgas = state.celula[state.ncel - 1].MR - state.celula[state.ncel - 1].MliqiniR;
        double rholc = state.celula[state.ncel].fluicol.MasEspFlu(state.celula[state.ncel].pres, state.celula[state.ncel].temp);
        double betEF = state.celula[state.ncel].bet;
        double tit = fabs(massgas / masentrada);

        double jtlM = (1. - betEF) * state.celula[state.ncel].flui.JTL(state.celula[state.ncel].pres, state.celula[state.ncel].temp) - betEF / rholc;
        double jtgM = state.celula[state.ncel].flui.JTG(state.celula[state.ncel].pres, state.celula[state.ncel].temp);
        state.tempSup = state.celula[state.ncel].temp + ((1. - tit) * jtlM + tit * jtgM) * (state.celula[state.ncel].pres - state.celula[state.ncel].pres);

    } else
        state.tempSup = state.celula[state.ncel - 1].temp;
}

} // namespace sisprod::thermal
