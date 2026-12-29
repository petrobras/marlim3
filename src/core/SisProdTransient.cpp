#include "SisProdTrendOutput.h"
#include "SisProdFluidTracking.h"
#include "SisProdGasLift.h"
#include "SisProdThermal.h"
#include "SisProdTransient.h"
#include "SisProdTransientInternal.h"

#include "Acidentes2.h"
#include "Leitura.h"
#include "SisProdConstants.h"
#include "Matriz.h"
#include "Vetor.h"
#include "solver3DPoisson.h"
#include "celula3.h"
#include "celulaGas.h"
#include "SimulationContext.h"
#include "RunInfo.h"
#include "UnitConversions.h"

#include <math.h>
#include <numbers>

namespace sisprod::transient {

namespace {

const ProFlu &reverseFlowFluid(const ProFlu *collectorFluid) {
    static const ProFlu defaultFluid;
    return collectorFluid != nullptr ? *collectorFluid : defaultFluid;
}

double flowQuality(double gasMassFlow, double totalMassFlow) {
    return fabs(gasMassFlow / totalMassFlow);
}

double inSituGasMassFraction(const Cel &cell, double voidFraction, double pres, double mixtureDensity) {
    return voidFraction * cell.flui.MasEspGas(pres, cell.temp) / mixtureDensity;
}

void updateValveBoxStates(const TransientStepState &state) {
    for (int boxIndex = 0; boxIndex < state.arq.vecCaixa.size(); boxIndex++) {
        const int i = state.arq.vecCaixa[boxIndex].posic;
        state.arq.vecCaixa[boxIndex].estadotermo(state.celula[i], state.celula[i + 1]);
    }
}

void writeLiquidInventory(const TransientStepState &state, std::ostream &output) {
    int masterCell = state.arq.master1.posic;
    double liquidVolume = 0.;
    for (int j = 0; j < masterCell; j++) {
        liquidVolume += (1. - state.celula[j].alf) * state.celula[j].duto.area * state.celula[j].dx;
    }
    output << "Volume de liquido a montante da Master1 a P&T= " << liquidVolume << " (m3); " << endl;
    liquidVolume = 0.;
    for (int j = masterCell; j < state.arq.ncelp; j++) {
        liquidVolume += (1. - state.celula[j].alf) * state.celula[j].duto.area * state.celula[j].dx;
    }
    output << "Volume de liquido a jusante da Master1 a P&T= " << liquidVolume << " (m3); " << endl;
    liquidVolume = 0.;
    for (int j = 0; j < masterCell; j++) {
        double pres = state.celula[j].pres;
        double temp = state.celula[j].temp;
        double bo = state.celula[j].flui.BOFunc(pres, temp);
        double ba = state.celula[j].flui.BAFunc(pres, temp);
        double waterCut = state.celula[j].FW;
        double complementaryFraction = state.celula[j].bet;
        double complementaryDensity = state.celula[j].fluicol.MasEspFlu(pres, temp);
        double standardComplementaryDensity = state.celula[j].fluicol.rholStd;
        double hol = (1. - state.celula[j].alf);
        double producedOilVolume = (1 - complementaryFraction) * (1 - waterCut) * hol / bo;
        double complementaryVolume =
            complementaryFraction * hol * complementaryDensity / standardComplementaryDensity;
        double producedWaterVolume = (1 - complementaryFraction) * (waterCut)*hol / ba;
        liquidVolume += (producedOilVolume + complementaryVolume + producedWaterVolume) *
                        state.celula[j].duto.area * state.celula[j].dx;
    }
    output << "Volume de liquido a montante da Master1 'standard'= " << liquidVolume << " (Sm3); " << endl;
    liquidVolume = 0.;
    for (int j = masterCell; j < state.arq.ncelp; j++) {
        double pres = state.celula[j].pres;
        double temp = state.celula[j].temp;
        double bo = state.celula[j].flui.BOFunc(pres, temp);
        double ba = state.celula[j].flui.BAFunc(pres, temp);
        double waterCut = state.celula[j].FW;
        double complementaryFraction = state.celula[j].bet;
        double complementaryDensity = state.celula[j].fluicol.MasEspFlu(pres, temp);
        double standardComplementaryDensity = state.celula[j].fluicol.rholStd;
        double hol = (1. - state.celula[j].alf);
        double producedOilVolume = (1 - complementaryFraction) * (1 - waterCut) * hol / bo;
        double complementaryVolume =
            complementaryFraction * hol * complementaryDensity / standardComplementaryDensity;
        double producedWaterVolume = (1 - complementaryFraction) * (waterCut)*hol / ba;
        liquidVolume += (producedOilVolume + complementaryVolume + producedWaterVolume) *
                        state.celula[j].duto.area * state.celula[j].dx;
    }
    output << "Volume de liquido a jusante da Master1 'standard'= " << liquidVolume << " (Sm3); " << endl;
}

void advanceCouplingIteration(const TransientSolveState &state, const TransientDependencies &dependencies, int kontaAcop, int celpos, int vExpli, int ciclomax, double titRev, double alfRev, double betRev) {
    prepareCouplingModelFlags(state, celpos);
    evolveFractions(state.step, alfRev, betRev, kontaAcop);
    for (int i = 0; i <= state.step.ncel; i++) {
        if (state.step.celula[i].acsr.tipo == kAccessoryRadialPorous) {
            state.step.celula[i].acsr.radialPoro.avancoSW(state.step.dt);
            if (state.step.celula[i].acsr.radialPoro.reinicia == -1) {
                if (state.step.reinicia > -1)
                    state.step.reinicia = -1;
            }
        } else if (state.step.celula[i].acsr.tipo == kAccessoryPorous2D) {
            state.step.celula[i].acsr.poroso2D.avancoSW(state.step.dt);
            if (state.step.celula[i].acsr.poroso2D.reinicia == -1) {
                if (state.step.reinicia > -1)
                    state.step.reinicia = -1;
            }
        }
    }

    TimeStepPolicies::apply<TimeStepHook::CouplingIterationStart>(
        {state.step, kontaAcop, vExpli});
    restartCouplingFractions(state, dependencies, kontaAcop, alfRev, betRev);
    updatePig(state.step);

    if (kontaAcop == 0)
        state.dtCicMin = state.step.dt;

    TimeStepPolicies::apply<TimeStepHook::AfterPigUpdate>({state.step, kontaAcop, vExpli});

    double fonteG = 0.;
    double fonteP = 0.;
    double fonteC = 0.;
    if (state.step.modeloCompleto == 1) {
        fonteC = state.step.celula[state.step.ncel].fontemassCR;
        fonteP = state.step.celula[state.step.ncel].fontemassLR;
        fonteG = state.step.celula[state.step.ncel].fontemassGR;
    }

    applyOutletPressureCondition(state.step, titRev, alfRev, betRev);
    thermal::updateFlowPartitionTerms(dependencies.thermal, dependencies.thermalDependencies, 0, vExpli);

    if (state.step.celula[state.step.ncel].alf < 0.05 && state.step.masChkSup == 1)
        state.step.celula[state.step.ncel].alf = 0.05;

    for (int j = 0; j <= state.step.arq.nvalv; j++) {
        int celposAux;
        if (j > 0)
            celposAux = state.step.arq.valv[j - 1].posicP;
        else
            celposAux = celpos;
        if (state.step.celula[celposAux].alf < 0.05 && state.step.valveAreaRatiosAfterUpdate[j] <= state.step.arq.master1.razareaativ)
            state.step.celula[celposAux].alf = 0.05;
    }

    solvePressureVolumeCoupling(state.step, vExpli);

    if (kontaAcop < 1 * state.step.modeloCompleto) {
        for (int i = 0; i <= state.step.ncel; i++) {
            state.step.celula[i].dpdt = 1 * (state.step.productionSolution[2 * i + 1] - state.step.celula[i].pres) / state.step.celula[i].dt;
            state.step.celula[i].dpdtIni = state.step.celula[i].dpdt;
        }
    }
    if (kontaAcop == 1 * state.step.modeloCompleto || state.step.arq.cicloAcopTerm == 1) {
        updateCells(state.step, vExpli);
    }
    if (state.step.arq.cicloAcopTerm == 1 && state.step.modeloCompleto == 1) {
        if (kontaAcop < 1 * state.step.modeloCompleto)
            for (int i = 0; i <= state.step.ncel; i++)
                state.step.celula[i].dpdt = state.step.celula[i].d2pdt2;
        thermal::advanceTransientEnergy(dependencies.thermal, state.step, kontaAcop, ciclomax);
    }
    restoreIntermediateCouplingState(state, kontaAcop, fonteG, fonteP, fonteC);

}

void writeProfiles(const TransientSolveState &state, int nrede) {
    if (state.step.arq.nperfisp > 0) {
        if (profileIsDue(state.step, state.step.arq.profp.tempo, state.kontaTempoProf)) {
            state.step.arq.imprimeProfile(state.step.celula, state.step.flut, (*state.step.vg1dSP).lixo5, state.step.indTramo, nrede);
            state.step.arq.profp.tempo[state.kontaTempoProf] = (*state.step.vg1dSP).lixo5;
            advanceProfileIndex(state.kontaTempoProf, state.step.arq.profp.n);
        }
    }
    if (state.step.arq.nperfisg > 0 && state.step.arq.lingas > 0) {
        if (profileIsDue(state.step, state.step.arq.profg.tempo, state.kontaTempoProfG)) {
            state.step.arq.imprimeProfileG(state.step.celulaG, state.step.flutG, (*state.step.vg1dSP).lixo5, state.step.indTramo, nrede);
            state.step.arq.profg.tempo[state.kontaTempoProfG] = (*state.step.vg1dSP).lixo5;
            advanceProfileIndex(state.kontaTempoProfG, state.step.arq.profg.n);
        }
    }
    if (state.step.arq.nperfistransp > 0) {
        if (profileIsDue(state.step, state.step.arq.proftransp.tempo, state.kontaTempoTransProf)) {
            state.step.arq.imprimeProfileTrans(state.step.celula, state.step.ncelperftransp.data(), (*state.step.vg1dSP).lixo5, state.step.indTramo, nrede);
            state.step.arq.proftransp.tempo[state.kontaTempoTransProf] = (*state.step.vg1dSP).lixo5;
            advanceProfileIndex(state.kontaTempoTransProf, state.step.arq.proftransp.n);
        }
    }
    if (state.step.arq.nperfistransg > 0 && state.step.arq.lingas > 0) {
        if (profileIsDue(state.step, state.step.arq.proftransg.tempo, state.kontaTempoTransProfG)) {
            state.step.arq.imprimeProfileTransG(state.step.celulaG, state.ncelperftransg.data(), (*state.step.vg1dSP).lixo5, state.step.indTramo, nrede);
            state.step.arq.proftransg.tempo[state.kontaTempoTransProfG] = (*state.step.vg1dSP).lixo5;
            advanceProfileIndex(state.kontaTempoTransProfG, state.step.arq.proftransg.n);
        }
    }
    if (state.step.arq.nCelUnit>0) {
        for(int iCelU=0;iCelU<state.step.arq.nCelUnit;iCelU++){
            if (profileIsDue(state.step, state.step.arq.celUnit[iCelU].tempo, state.kontaTempoCelUni[iCelU])) {
                state.step.arq.relatorioCelulaUnitaria(state.step.celula,state.step.arq.celUnit[iCelU].posicP, state.step.indTramo,nrede);
                state.step.arq.celUnit[iCelU].tempo[state.kontaTempoCelUni[iCelU]] = (*state.step.vg1dSP).lixo5;
                advanceProfileIndex(state.kontaTempoCelUni[iCelU], state.step.arq.celUnit[iCelU].parserie);
            }
        }
    }
}

void writeTrends(const TransientSolveState &state, const TransientDependencies &dependencies, int ordemImpT, double velmaxdesc, int nrede) {
    if (state.step.arq.ntendp > 0) {
        for (int i = 0; i < state.step.arq.ntendp; i++) {
            if (state.resettrend[i] == 0) {
                if ((*state.step.vg1dSP).lixo5 < 1e-15)
                    trendoutput::writeProductionTrendHeader(dependencies.trends, i, nrede);
                if ((*state.step.vg1dSP).lixo5 > 1e-15)
                    state.step.arq.imprimeTrend(state.step.celula, state.MatTrendP[i], (*state.step.vg1dSP).lixo5, i, state.ntrend[i]);
                state.ntrend[i]++;
            }
            if (ordemImpT == 1) {
                trendoutput::writeProductionTrendRows(dependencies.trends, i, nrede);
                state.ntrendB[i] = state.ntrend[i];
            }
            state.resettrend[i] += state.step.dt;
            if (state.resettrend[i] > state.step.arq.trendp[i].dt)
                state.resettrend[i] = 0;
        }
    }
    if (state.step.arq.ntendg > 0 && state.step.arq.lingas > 0) {
        for (int i = 0; i < state.step.arq.ntendg; i++) {
            if (state.resettrendg[i] == 0 || (*state.step.vg1dSP).lixo5 < 1e-15) {
                if ((*state.step.vg1dSP).lixo5 < 1e-15)
                    trendoutput::writeGasLineTrendHeader(dependencies.trends, i, nrede);
                state.step.arq.imprimeTrendG(state.step.celulaG, state.MatTrendG[i], (*state.step.vg1dSP).lixo5, i, state.ntrendg[i], velmaxdesc);
                state.ntrendg[i]++;
            }
            if (ordemImpT == 1) {
                trendoutput::writeGasLineTrendRows(dependencies.trends, i, nrede);
                state.ntrendgB[i] = state.ntrendg[i];
            }
            state.resettrendg[i] += state.step.dt;
            if (state.resettrendg[i] > state.step.arq.trendg[i].dt)
                state.resettrendg[i] = 0;
        }
    }
    if (state.step.arq.ntendtransp > 0) {
        for (int i = 0; i < state.step.arq.ntendtransp; i++) {
            if (state.resettrendtrans[i] == 0 || (*state.step.vg1dSP).lixo5 < 1e-15) {
                if ((*state.step.vg1dSP).lixo5 < 1e-15)
                    trendoutput::writeProductionCrossSectionTrendHeader(dependencies.trends, i);
                state.MatTrendTransP[i][state.productionCrossSectionTrendCounts[i]][0] = (*state.step.vg1dSP).lixo5;
                int poscel = state.step.arq.trendtransp[i].posic;
                int poscam = state.step.arq.trendtransp[i].camada - 1;
                int posdiscre = state.step.arq.trendtransp[i].discre - 1;
                state.MatTrendTransP[i][state.productionCrossSectionTrendCounts[i]][1] = state.step.celula[poscel].calor.Tcamada[poscam][posdiscre];
                state.productionCrossSectionTrendCounts[i]++;
            }
            if (ordemImpT == 1) {
                trendoutput::writeProductionCrossSectionTrendRows(dependencies.trends, i);
                state.productionCrossSectionTrendBufferedCounts[i] = state.productionCrossSectionTrendCounts[i];
            }
            state.resettrendtrans[i] += state.step.dt;
            if (state.resettrendtrans[i] > state.step.arq.trendtransp[i].dt)
                state.resettrendtrans[i] = 0;
        }
    }
    if (state.step.arq.ntendtransg > 0 && state.step.arq.lingas > 0) {
        for (int i = 0; i < state.step.arq.ntendtransg; i++) {
            if (state.resettrendtransg[i] == 0 || (*state.step.vg1dSP).lixo5 < 1e-15) {
                if ((*state.step.vg1dSP).lixo5 < 1e-15)
                    trendoutput::writeGasLineCrossSectionTrendHeader(dependencies.trends, i);
                state.MatTrendTransG[i][state.gasCrossSectionTrendCounts[i]][0] = (*state.step.vg1dSP).lixo5;
                int poscel = state.step.arq.trendtransg[i].posic;
                int poscam = state.step.arq.trendtransg[i].camada - 1;
                int posdiscre = state.step.arq.trendtransg[i].discre - 1;
                state.MatTrendTransG[i][state.gasCrossSectionTrendCounts[i]][1] = state.step.celulaG[poscel].calor.Tcamada[poscam][posdiscre];
                state.gasCrossSectionTrendCounts[i]++;
            }
            if (ordemImpT == 1) {
                trendoutput::writeGasLineCrossSectionTrendRows(dependencies.trends, i);
                state.gasCrossSectionTrendBufferedCounts[i] = state.gasCrossSectionTrendCounts[i];
            }
            state.resettrendtransg[i] += state.step.dt;
            if (state.resettrendtransg[i] > state.step.arq.trendtransg[i].dt)
                state.resettrendtransg[i] = 0;
        }
    }
}

void writeScreenOutput(const TransientSolveState &state, const chrono::steady_clock::time_point &begin, const chrono::steady_clock::time_point &end) {
    if (state.step.arq.saidaTela == 1) {
        cout << state.step.kSP << "  " << (*state.step.vg1dSP).lixo5 << " " << state.step.dt << " "
             << state.step.titVerifica;
        for (int i = 0; i < state.step.arq.ntela; i++) {
            int posic = state.step.arq.tela[i].posic;
            if (state.step.arq.tela[i].col == 1) {
                switch (state.step.arq.tela[i].var) {
                case 1:
                    cout << " " << state.step.modeloCompleto;
                    break;
                case 2:
                    cout << " " << state.step.celula[posic].temp;
                    break;
                case 3:
                    cout << " " << state.step.celula[posic].alf;
                    break;
                case 4:
                    cout << " " << state.step.celula[posic].bet;
                    break;
                case 5:
                    cout << " " << (state.step.celula[posic].QG / state.step.celula[posic].duto.area);
                    break;
                case 6:
                    cout << " " << (state.step.celula[posic].QL / state.step.celula[posic].duto.area);
                    break;
                }
            } else {
                switch (state.step.arq.tela[i].var) {
                case 1:
                    cout << " " << state.step.celulaG[posic].pres;
                    break;
                case 2:
                    cout << " " << state.step.celulaG[posic].temp;
                    break;
                case 3:
                    cout << " " << (state.step.celulaG[posic].VGasR / state.step.celulaG[posic].duto.area);
                    break;
                }
            }
        }
        cout << " " << chrono::duration_cast<std::chrono::microseconds>(end - begin).count();
        cout << endl;
    }
}

void writeEventLog(const TransientSolveState &state, int maxEvento) {
    if (state.contaLog < maxEvento) {
        while (fabs(state.step.arq.logevento[state.contaLog].instante - (*state.step.vg1dSP).lixo5) < state.step.dt) {
            time_t now = time(0);
            tm *ltm = localtime(&now);
            ostringstream saidaT;
            appendLogPath(saidaT, state);
            string tmp = saidaT.str();
            ofstream escreveIni(tmp.c_str(), ios_base::app);
            escreveIni << "************************************************************************************************"
                       << endl;
            escreveIni << "Evento Externo = ";
            escreveIni << state.step.arq.logevento[state.contaLog].instante << " ; ";
            escreveIni << state.step.arq.logevento[state.contaLog].duracao << " ; ";
            escreveIni << state.step.arq.logevento[state.contaLog].estIni << " ; ";
            escreveIni << state.step.arq.logevento[state.contaLog].estFim << " ; ";
            escreveIni << state.step.arq.logevento[state.contaLog].descricao << " ; ";
            writeLogTimestamp(escreveIni, ltm);
            state.contaLog++;

            escreveIni.close();
        }
    }
}

void writeProgressReport(const TransientSolveState &state, int MaxKontaImpres) {
    if (progressReportIsDue(state, MaxKontaImpres)) {
        if (state.step.arq.saidaTela == 0)
            cout << (*state.step.vg1dSP).lixo5 * (100.) / state.step.arq.tfinal << " % da simulacao alcancado" << endl;
        state.KontaImprime = 0;
        ostringstream saidaT;
        appendLogPath(saidaT, state);
        string tmp = saidaT.str();
        ofstream escreveIni(tmp.c_str(), ios_base::app);
        escreveIni << "************************************************************************************************"
                   << endl;
        escreveIni << "Percentual alcancado = " << (*state.step.vg1dSP).lixo5 * (100.) / state.step.arq.tfinal << " % da simulacao alcancado" << endl;
        escreveIni << "| Passo de Tempo = " << state.step.kSP << "| Tempo (s) = " << (*state.step.vg1dSP).lixo5 << "| Incremento de Tempo (s) = " << state.step.dt
                   << " |" << " Incremento de Tempo Medio CFL (s) = "
                   << state.step.dtCFLMed << "| Incremento de Tempo Medio Simulado (s) = " << state.step.dtSimMed
                   << " |" << endl;
        if (state.step.arq.imprimeInventario == 1)
            writeLiquidInventory(state.step, escreveIni);
        for (int i = 0; i < state.step.arq.ntela; i++) {
            int posic = state.step.arq.tela[i].posic;
            if (state.step.arq.tela[i].col == 1) {
                switch (state.step.arq.tela[i].var) {
                case 1:
                    escreveIni << " Pressao na Linha de Producao (kgf/cm2), Celula " << posic << " = " << state.step.celula[posic].pres
                               << endl;
                    break;
                case 2:
                    escreveIni << " Temperatura na Linha de Producao (C), Celula " << posic << " = " << state.step.celula[posic].temp
                               << endl;
                    break;
                case 3:
                    escreveIni << " Fracao de Vazio na Linha de Producao (-), Celula " << posic << " = " << state.step.celula[posic].alf
                               << endl;
                    break;
                case 4:
                    escreveIni << " Fracao Beta na Linha de Producao (-), Celula " << posic << " = " << state.step.celula[posic].bet
                               << endl;
                    break;
                case 5:
                    escreveIni << " Velocidade Superficial de Gas na Linha de Producao (m/s), Celula " << posic << " = "
                               << (state.step.celula[posic].QG / state.step.celula[posic].duto.area) << endl;
                    break;
                case 6:
                    escreveIni << " Velocidade Superficial de Liquido na Linha de Producao (m/s), Celula " << posic << " = "
                               << (state.step.celula[posic].QL / state.step.celula[posic].duto.area) << endl;
                    break;
                }
            } else {
                switch (state.step.arq.tela[i].var) {
                case 1:
                    escreveIni << " Pressao na Linha de Servico (kgf/cm2), Celula " << posic << " = " << state.step.celulaG[posic].pres
                               << endl;
                    break;
                case 2:
                    escreveIni << " Temperatura na Linha de Servico (C), Ceula " << posic << " = " << state.step.celulaG[posic].temp
                               << endl;
                    break;
                case 3:
                    escreveIni << " Velocidade de Gas na Linha de Servico (m/s), Celula " << posic << " = "
                               << (state.step.celulaG[posic].VGasR / state.step.celulaG[posic].duto.area) << endl;
                    break;
                }
            }
        }
        writeRunCompletionReport(state, escreveIni);

        time_t now = time(0);
        tm *ltm = localtime(&now);
        writeLogTimestamp(escreveIni, ltm);

        escreveIni.close();
    }
}

void fillMiniTableCornersAtMinPressure(const TransientStepState &state, ProFlu &fluC, ProFlu &flui) {
    fillMiniTableCorner(state, fluC, flui, 0, 0);
    flui.miniTabDin.PBF[0] =
        fluC.PB(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    fillMiniTableCorner(state, fluC, flui, 0, 1);
    flui.miniTabDin.PBF[1] =
        fluC.PB(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
}

void fillMiniTableCornersAtMaxPressure(const TransientStepState &state, ProFlu &fluC, ProFlu &flui) {
    fillMiniTableCorner(state, fluC, flui, 1, 0);
    fillMiniTableCorner(state, fluC, flui, 1, 1);
}

void assignCellTimeSteps(const TransientStepState &state) {
    for (int i = 0; i <= state.ncel; i++) {
        state.celula[i].dt = state.dt;
        state.celula[i].dt1 = state.dt;
        state.celula[i].dt2 = state.dt;
        state.celula[i].dtPig = state.dt;
    }
}

bool profileIsDue(const TransientStepState &state, double *const &times, const int &index) {
    return (*state.vg1dSP).lixo5 > (*state.vg1dSP).localtiny &&
           (*state.vg1dSP).lixo5 <= times[index] &&
           (*state.vg1dSP).lixo5 + state.dt >= times[index];
}

void advanceProfileIndex(int &index, const int &limit) {
    index++;
    if (index >= limit)
        index--;
}

void appendLogPath(std::ostringstream &saidaT, const TransientSolveState &state) {
    if (state.step.indTramo < 0) {
        saidaT << state.tmpLog;
    } else {
        saidaT << "Tramo" << state.step.indTramo << "-" << state.tmpLog;
    }
}

void writeLogTimestamp(std::ostream &escreveIni, const std::tm *ltm) {
    escreveIni << "datahora = ";
    escreveIni << ltm->tm_mday << "/";
    escreveIni << 1 + ltm->tm_mon << "/";
    escreveIni << 1900 + ltm->tm_year << " ";
    escreveIni << 0 + ltm->tm_hour << ":";
    escreveIni << 0 + ltm->tm_min << ":";
    escreveIni << 0 + ltm->tm_sec;
    escreveIni << endl;
}

void writeRunCompletionReport(const TransientSolveState &state, std::ostream &escreveIni) {
    if (fabs((*state.step.vg1dSP).lixo5 - state.step.arq.tfinal) <= state.step.dt) {
        time_t now = time(0);
        tm *ltm = localtime(&now);
        int diaFim = (ltm->tm_mday);
        int horaFim;
        if (diaFim == diaIni)
            horaFim = ltm->tm_hour;
        else
            horaFim = ltm->tm_hour + 24;
        horaFim *= 3600;
        int minutoFim = 60 * ltm->tm_min;
        int segundoFim = ltm->tm_sec;
        int totalFim = horaFim + minutoFim + segundoFim;
        int totalIni = horaIni * 3600 + minutoIni * 60 + segundoIni;
        writeLiquidInventory(state.step, escreveIni);
        escreveIni << "     DURACAO    " << totalFim - totalIni << " segundos " << endl;
        escreveIni << "     Versao    " << versao << endl;
        if (state.step.arq.saidaClassica == 1) {
            srand(time(NULL));
            int frase = rand() % 16;
            escreveIni << "*******************************************************************************" << endl;
            escreveIni << "                                  UFA!!!!!!!!                                  " << endl;
            escreveIni << state.closingTitles[frase] << endl;
            escreveIni << state.closingSubtitles[frase] << endl;
            escreveIni << "*******************************************************************************" << endl;
        } else
            escreveIni << "                                 FIM                                  " << endl;
    }
}

bool progressReportIsDue(const TransientSolveState &state, int MaxKontaImpres) {
    return (fabs((*state.step.vg1dSP).lixo5 * (100. / 5.) / state.step.arq.tfinal - round((*state.step.vg1dSP).lixo5 * (100. / 5.) / state.step.arq.tfinal)) < 0.5 * state.step.dt * (100 / 5.) / state.step.arq.tfinal) || state.KontaImprime > MaxKontaImpres || ((*state.step.vg1dSP).lixo5 + state.step.dt >= state.step.arq.tfinal);
}

double updateInteriorAuxiliaryPressure(const TransientStepState &state, int i) {
    Cel &cell = state.celula[i];
    Cel &upstreamCell = state.celula[i - 1];
    double dx = 0.5 * cell.dx;
    double dia = cell.duto.a;
    double area = 0.25 * std::numbers::pi * dia * dia;
    double si = cell.duto.peri;
    double alfmed = cell.alf;
    double rhog = cell.flui.MasEspGas(cell.pres, cell.temp);
    double rhol = (1 - cell.bet) * cell.flui.MasEspLiq(cell.pres, cell.temp) + cell.bet * cell.fluicol.MasEspFlu(cell.pres, cell.temp);
    double ugsmed = (cell.MC - cell.Mliqini) / (area * rhog);
    double ulsmed = cell.Mliqini / (area * rhol);
    double j = ugsmed + ulsmed;

    double rhomix = alfmed * rhog + (1 - alfmed) * rhol;
    double viscmix = alfmed * cell.flui.ViscGas(cell.pres, cell.temp) + (1 - alfmed) * ((1 - cell.bet) * cell.flui.ViscOleo(cell.pres, cell.temp) + cell.bet * cell.fluicol.VisFlu(cell.pres, cell.temp));

    double re1;
    if (cell.duto.revest == 0)
        re1 = cell.Rey(cell.duto.a, j, rhomix, viscmix);
    else {
        double dhid = 4 * area / si;
        re1 = cell.Rey(dhid, j, rhomix, viscmix);
    }
    double f1 = cell.fric(re1, cell.duto.rug / dia);
    double medpres;
    if (state.arq.MedSimpPresFront == 0) {
        if (cell.presaux <= 10)
            medpres = 1;
        else
            medpres = 0.;
    } else
        medpres = 1;
    double gradfric = (1 - medpres) * 0.5 * f1 * rhomix * (fabs(j) * j) * si * dx / area;
    double gradhidro = (1 - medpres) * kGravity * sin(cell.duto.teta) * rhomix * dx;
    cell.presauxini = cell.presaux;
    cell.presaux = cell.pres + (gradfric + gradhidro - upstreamCell.acsr.dpB) / units::kPascalPerKgfPerCm2;
    cell.dpresaux = 0.5 * (gradfric + gradhidro - upstreamCell.acsr.dpB) / units::kPascalPerKgfPerCm2;
    dx = 0.5 * cell.dxL;
    dia = upstreamCell.duto.a;
    area = 0.25 * std::numbers::pi * dia * dia;
    si = upstreamCell.duto.peri;
    alfmed = upstreamCell.alf;
    rhog = upstreamCell.flui.MasEspGas(upstreamCell.pres, upstreamCell.temp);
    rhol = (1 - upstreamCell.bet) * upstreamCell.flui.MasEspLiq(upstreamCell.pres, upstreamCell.temp) + upstreamCell.bet * upstreamCell.fluicol.MasEspFlu(upstreamCell.pres, upstreamCell.temp);
    ugsmed = (upstreamCell.MC - upstreamCell.Mliqini) / (area * rhog);
    ulsmed = upstreamCell.Mliqini / (area * rhol);
    j = ugsmed + ulsmed;

    rhomix = alfmed * rhog + (1 - alfmed) * rhol;
    viscmix = alfmed * upstreamCell.flui.ViscGas(upstreamCell.pres, upstreamCell.temp) + (1 - alfmed) * ((1 - upstreamCell.bet) * upstreamCell.flui.ViscOleo(upstreamCell.pres, upstreamCell.temp) + upstreamCell.bet * upstreamCell.fluicol.VisFlu(upstreamCell.pres, upstreamCell.temp));

    if (upstreamCell.duto.revest == 0)
        re1 = upstreamCell.Rey(upstreamCell.duto.a, j, rhomix, viscmix);
    else {
        double dhid = 4 * area / si;
        re1 = upstreamCell.Rey(dhid, j, rhomix, viscmix);
    }
    f1 = upstreamCell.fric(re1, upstreamCell.duto.rug / dia);

    gradfric = (1 - medpres) * 0.5 * f1 * rhomix * (fabs(j) * j) * si * dx / area;
    gradhidro = (1 - medpres) * kGravity * sin(upstreamCell.duto.teta) * rhomix * dx;

    if (upstreamCell.acsr.tipo != kAccessoryChoke || upstreamCell.acsr.chk.AreaGarg > upstreamCell.acsr.chk.AreaTub * 0.5)
        cell.presaux = 0.5 * (cell.presaux) +
                            0.5 * (upstreamCell.pres - (gradfric + gradhidro) / units::kPascalPerKgfPerCm2);
    cell.dpresaux -= 0.5 * (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;
    upstreamCell.presauxRini = upstreamCell.presauxR;
    upstreamCell.presauxR = cell.presaux;
    if (i < state.ncel) {
        state.celula[i + 1].presauxLini = state.celula[i + 1].presauxL;
        state.celula[i + 1].presauxL = cell.presaux;
    }
    return area;
}

void updateInteriorVolumeFlows(const TransientStepState &state, int i, double area) {
    Cel &cell = state.celula[i];
    Cel &upstreamCell = state.celula[i - 1];
    double tmed = upstreamCell.temp;
    if (cell.VTemper < 0.)
        tmed = cell.temp;

    ProFlu flud;
    if (cell.Mliqini < 0.)
        flud = cell.flui;
    else
        flud = upstreamCell.flui;

    double betI;
    if (((cell.MC - cell.Mliqini) * 0 + 1 * cell.Mliqini) < 0)
        betI = cell.bet;
    else
        betI = cell.betL;

    const FacePhaseDensities densities = facePhaseDensitiesOf(state, i, flud, tmed, betI);
    double rhol = densities.liquid;
    double rg = densities.gas;
    double vLiqTest = 1 + 0 * fabs(cell.Mliqini / (rhol * area));
    double vGasTest = 1 + 0 * fabs((cell.MC - cell.Mliqini) / (rg * area));

    cell.QLini = cell.QL;
    if (vLiqTest > 1e-3)
        cell.QL = cell.Mliqini / rhol;
    else {
        cell.QL = 0.;
        cell.MC = (cell.MC - cell.Mliqini);
        cell.Mliqini = 0;
        state.celula[i + 1].ML = upstreamCell.MR = cell.MC;
        state.celula[i + 1].MliqiniL = upstreamCell.MliqiniR = cell.Mliqini;
    }
    cell.QGini = cell.QG;
    if (vGasTest > 1e-3)
        cell.QG = (cell.MC - cell.Mliqini) / rg;
    else {
        cell.QG = 0;
        cell.MC = cell.Mliqini;
        state.celula[i + 1].ML = upstreamCell.MR = cell.MC;
    }
    upstreamCell.QLRini = upstreamCell.QLR;
    upstreamCell.QLR = cell.QL;
    if (i < state.ncel) {
        state.celula[i + 1].QLLini = state.celula[i + 1].QLL;
        state.celula[i + 1].QLL = cell.QL;
    }
}

void updateOutletAuxiliaryPressure(const TransientStepState &state, int i) {
    Cel &cell = state.celula[i];
    Cel &upstreamCell = state.celula[i - 1];
    double dx = 0.5 * cell.dx;
    double dia = cell.duto.a;
    double area = 0.25 * std::numbers::pi * dia * dia;
    double si = cell.duto.peri;
    double alfmed = cell.alf;
    double rhog = cell.flui.MasEspGas(cell.pres, cell.temp);
    double rhol = (1 - cell.bet) * cell.flui.MasEspLiq(cell.pres, cell.temp) + cell.bet * cell.fluicol.MasEspFlu(cell.pres, cell.temp);
    double ugsmed = (cell.QG) / (area);
    double ulsmed = cell.QL / (area);
    double j = ugsmed + ulsmed;

    double rhomix = alfmed * rhog + (1 - alfmed) * rhol;
    double viscmix = alfmed * cell.flui.ViscGas(cell.pres, cell.temp) + (1 - alfmed) * ((1 - cell.bet) * cell.flui.ViscOleo(cell.pres, cell.temp) + cell.bet * cell.fluicol.VisFlu(cell.pres, cell.temp));

    double re1;
    if (cell.duto.revest == 0)
        re1 = cell.Rey(cell.duto.a, j, rhomix, viscmix);
    else {
        double dhid = 4 * area / si;
        re1 = cell.Rey(dhid, j, rhomix, viscmix);
    }
    double f1 = cell.fric(re1, cell.duto.rug / dia);
    double medpres = 0.;
    double gradfric = (1 - medpres) * 0.5 * f1 * rhomix * (fabs(j) * j) * si * dx / area;
    double gradhidro = (1 - medpres) * kGravity * sin(cell.duto.teta) * rhomix * dx;

    cell.presauxini = cell.presaux;
    cell.presaux = cell.pres + (gradfric + gradhidro - upstreamCell.acsr.dpB) / units::kPascalPerKgfPerCm2;
    cell.dpresaux = 0.5 * (gradfric + gradhidro - upstreamCell.acsr.dpB) / units::kPascalPerKgfPerCm2;
    dx = 0.5 * cell.dxL;
    dia = upstreamCell.duto.a;
    area = 0.25 * std::numbers::pi * dia * dia;
    si = upstreamCell.duto.peri;
    alfmed = upstreamCell.alf;
    rhog = upstreamCell.flui.MasEspGas(upstreamCell.pres, upstreamCell.temp);
    rhol = (1 - upstreamCell.bet) * upstreamCell.flui.MasEspLiq(upstreamCell.pres, upstreamCell.temp) + upstreamCell.bet * upstreamCell.fluicol.MasEspFlu(upstreamCell.pres, upstreamCell.temp);
    ugsmed = (upstreamCell.MC - upstreamCell.Mliqini) / (area * rhog);
    ulsmed = upstreamCell.Mliqini / (area * rhol);
    j = ugsmed + ulsmed;

    rhomix = alfmed * rhog + (1 - alfmed) * rhol;
    viscmix = alfmed * upstreamCell.flui.ViscGas(upstreamCell.pres, upstreamCell.temp) + (1 - alfmed) * ((1 - upstreamCell.bet) * upstreamCell.flui.ViscOleo(upstreamCell.pres, upstreamCell.temp) + upstreamCell.bet * upstreamCell.fluicol.VisFlu(upstreamCell.pres, upstreamCell.temp));

    if (upstreamCell.duto.revest == 0)
        re1 = upstreamCell.Rey(upstreamCell.duto.a, j, rhomix, viscmix);
    else {
        double dhid = 4 * area / si;
        re1 = upstreamCell.Rey(dhid, j, rhomix, viscmix);
    }
    f1 = upstreamCell.fric(re1, upstreamCell.duto.rug / dia);
    gradfric = (1 - medpres) * 0.5 * f1 * rhomix * (fabs(j) * j) * si * dx / area;
    gradhidro = (1 - medpres) * kGravity * sin(upstreamCell.duto.teta) * rhomix * dx;

    cell.presaux = 0.5 * (cell.presaux) +
                        0.5 * (upstreamCell.pres - (gradfric + gradhidro) / units::kPascalPerKgfPerCm2);
    cell.dpresaux -= 0.5 * (gradfric + gradhidro) / units::kPascalPerKgfPerCm2;
    upstreamCell.presauxRini = upstreamCell.presauxR;
    upstreamCell.presauxR = cell.presaux;
    if (i < state.ncel) {
        state.celula[i + 1].presauxLini = state.celula[i + 1].presauxL;
        state.celula[i + 1].presauxL = cell.presaux;
    }
}

void updateOutletVolumeFlows(const TransientStepState &state, int i) {
    Cel &cell = state.celula[i];
    Cel &upstreamCell = state.celula[i - 1];
    double tmed = upstreamCell.temp;
    if (cell.VTemper < 0.)
        tmed = cell.temp;

    ProFlu flud;
    if (cell.Mliqini < 0.)
        flud = cell.flui;
    else
        flud = upstreamCell.flui;

    double betI;
    if (((cell.MC - cell.Mliqini) * 0.99 + 0.01 * cell.Mliqini) < 0)
        betI = cell.bet;
    else
        betI = cell.betL;

    const FacePhaseDensities densities = facePhaseDensitiesOf(state, i, flud, tmed, betI);
    double rhol = densities.liquid;
    double rg = densities.gas;

    cell.QL = cell.Mliqini / rhol;
    cell.QG = (cell.MC - cell.Mliqini) / rg;
    upstreamCell.QLR = cell.QL;
}

FacePhaseDensities facePhaseDensitiesOf(const TransientStepState &state, int i,
                                             const ProFlu &flud, double tmed, double betI) {
    double liquidDensity = flud.MasEspLiq(state.celula[i].presaux, tmed);
    double rhol = (1 - betI) * liquidDensity + betI * state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);
    double rg = flud.MasEspGas(state.celula[i].presaux, tmed);
    return {rhol, rg};
}

void applyChokeTimeStepControls(const TransientStepState &state) {
    constexpr int multChoke = 1;
    double mgas = state.celula[state.ncel].MC - state.celula[state.ncel].Mliqini;
    double mgas0 = state.celula[state.ncel].MCini - state.celula[state.ncel].Mliqini0;
    if (state.arq.RelaxaDTChoke == 0 &&
        (((*state.vg1dSP).lixo5 > 1e-15 && state.masChkSup == 1 && state.chokeSup.AreaGarg < 0.6 * state.celula[state.ncel - 1].duto.area &&
          state.chokeSup.AreaGarg > 1e-3 * state.celula[state.ncel - 1].duto.area &&
          ((state.celula[state.ncel].Mliqini >= 0 && state.celula[state.ncel].Mliqini0 < 0 && mgas > 0) || (state.celula[state.ncel].Mliqini >= 0 && mgas < 0 && mgas0 > 0))) ||
         state.kontaGolfada < multChoke * 200)) {

        if (state.kontaGolfada > multChoke * 200) {
            state.kontaGolfada = 0;
        }
        if (((state.celula[state.ncel].Mliqini >= 0 && state.celula[state.ncel].Mliqini0 < 0 && mgas > 0) ||
             (state.celula[state.ncel].Mliqini >= 0 && mgas < 0 && mgas0 > 0)) &&
            state.kontaGolfada > multChoke * 100)
            state.kontaGolfada = multChoke * 100;
        double progres = 1.;
        if (state.kontaGolfada > multChoke * 100) {
            progres = state.kontaGolfada - multChoke * 100;
        }
        state.dt *= (progres / (multChoke * 100.));
        state.kontaGolfada++;
    }
    if (state.chokeSup.AreaGarg >= 0.6 * state.celula[state.ncel - 1].duto.area)
        state.aberto = 1;
    if (fabs(state.presfim - state.pGSup) / state.presfim < 0.05 && state.aberto == 0 && state.dt > 1. && state.chokeSup.AreaGarg < 0.6 * state.celula[state.ncel - 1].duto.area &&
        state.chokeSup.AreaGarg > 1e-15 * state.celula[state.ncel - 1].duto.area)
        state.dt =
            1.;
    for (int i = 0; i < state.arq.eventoabre; i++) {
        if ((*state.vg1dSP).lixo5 > state.arq.Tevento[i] - state.arq.dtmax && (*state.vg1dSP).lixo5 < state.arq.Tevento[i] + 30) {
            if (state.dt > state.menorDx / 100.) {
                state.dt = state.menorDx / 100.;
            }
        }
    }
    state.mult = 0.8;
    if ((((*state.vg1dSP).lixo5 - 2 * state.arq.dtmax) > state.tMedMov && (fabs(state.presMedMov - state.presfim) / state.presfim > 0.4)) || (state.presfim < state.pGSup && state.masChkSup == 1 && state.chokeSup.AreaGarg > (1e-3) * state.celula[state.ncel - 1].duto.area) || (state.celula[state.ncel].alf <= 0.1 && state.chokeSup.AreaGarg < 0.6 * state.celula[state.ncel - 1].duto.area && state.chokeSup.AreaGarg > 1e-3 * state.celula[state.ncel - 1].duto.area && state.aberto == 0)) {
        double denominador = 10.;
        double progres = 0.95;

        if ((state.presfim < state.pGSup && state.masChkSup == 1)) {
            denominador = 100.;
            progres = 0.5;
            state.mult = pow(progres, 10. * fabs(state.pGSup - state.presfim) / state.presfim) * state.mult;
        } else if ((state.celula[state.ncel].alf <= 0.1 && state.chokeSup.AreaGarg < 0.6 * state.celula[state.ncel - 1].duto.area)) {
            denominador = 1000.;
            state.mult = (state.celula[state.ncel].alf + 1e-5) * state.mult;
        } else {
            state.mult = pow(progres, 10 * fabs(state.presMedMov - state.presfim) / state.presfim) * state.mult;
        }
        if (state.arq.dtmax * state.mult < state.menorDx / denominador)
            state.mult = (state.menorDx / denominador) / state.arq.dtmax;
        if (state.mult > 0.8)
            state.mult = 0.8;
    } else {
        if (state.celula[state.ncel].alf >= 0.11 || state.chokeSup.AreaGarg >= 0.6 * state.celula[state.ncel - 1].duto.area ||
            state.chokeSup.AreaGarg <= 1e-3 * state.celula[state.ncel - 1].duto.area || state.aberto == 1) {
            state.mult = state.mult / 0.95;
            if (state.mult > 0.8)
                state.mult = 0.8;
        }
    }
}

void restrictTimeStepByTransport(const TransientStepState &state) {
    for (int i = 0; i <= state.ncel; i++) {
        double jmix = 0.;
        double A1 = state.celula[i].duto.area;
        double dtaux;
        double alfteste = state.celula[i].alf;
        if (i > 0 && (state.celula[i].MC - state.celula[i].Mliqini) > 0)
            alfteste = state.celula[i - 1].alf;
        if (alfteste > 1e-9)
            jmix += fabs(
                (state.celula[i].MC - state.celula[i].Mliqini) / (A1 * state.celula[i].flui.MasEspGas(state.celula[i].pres, state.celula[i].temp) * (0 + 1 * alfteste)));
        if (fabs(state.celula[i].VTemper) > jmix)
            jmix = fabs(state.celula[i].VTemper);

        double jmixL = 0.;
        if (alfteste < 1 - 1e-5)
            jmixL = fabs(
                state.celula[i].Mliqini / (A1 * ((1. - state.celula[i].bet) * state.celula[i].rpC + state.celula[i].bet * state.celula[i].rcC) * (1. - 0 * alfteste)));
        if (fabs(jmixL) > jmix)
            jmix = fabs(jmixL);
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
}


void applyScheduledTimeStepEvents(const TransientStepState &state) {
    if (state.arq.evento.size() > state.indevento) {
        if ((*state.vg1dSP).lixo5 < state.arq.evento[state.indevento] && ((*state.vg1dSP).lixo5 + state.dt) > (state.arq.evento[state.indevento] + 0.1)) {
            state.dt = state.arq.evento[state.indevento] - (*state.vg1dSP).lixo5;
            state.indevento++;
        } else if ((*state.vg1dSP).lixo5 < state.arq.evento[state.indevento] && ((*state.vg1dSP).lixo5 + state.dt) >= (state.arq.evento[state.indevento]))
            state.indevento++;
    }

    state.EstadoMaster1 = 1;
    for (int i = 0; i < state.masterCloseCount; i++) {
        if ((*state.vg1dSP).lixo5 > state.fechaM1[i]) {
            for (int j = 0; j < state.masterOpenCount; j++) {
                if ((*state.vg1dSP).lixo5 < state.abreM1[j]) {
                    state.EstadoMaster1 = 0;
                    state.contaMaster1++;
                    if (state.contaMaster1 > 19)
                        state.contaMaster1 = 20;
                    if ((*state.vg1dSP).lixo5 >= state.abreM1[j] - state.dt)
                        state.contaMaster1 = 0;
                    break;
                }
            }
        }
    }
}

void penalizeOscillatingFractions(const TransientStepState &state) {
    int parada = 0;
    for (int i = 1; i < state.ncel; i++) {
        if (state.celula[i].acsr.tipo == kAccessoryChoke && state.celula[i].acsr.chk.AreaGarg <= 1e-15 * state.celula[i].acsr.chk.AreaTub)
            parada = 1;
        else if (state.chokeSup.AreaGarg <= 1.e-15 * state.chokeSup.AreaTub)
            parada = 1;
    }
    if (parada == 1) {
        Vcr<int> oscila(state.ncel, 0);
        for (int i = 0; i <= state.ncel; i++) {
            if (i > 0 && i < state.ncel) {
                if (fabs(state.celula[i - 1].alf - state.celula[i + 1].alf) < fabs(state.celula[i].alf - state.celula[i - 1].alf)) {
                    double area = state.celula[i].duto.area;
                    double vLiqTest = fabs(state.celula[i].QL / (area));
                    double vGasTest = fabs(state.celula[i].QG / (area));
                    if ((vLiqTest + vGasTest) > 0.1)
                        oscila[i] = 1;
                }
            }
        }
        int alarmOscila = 0;
        for (int i = 1; i <= state.ncel - 4; i++) {
            int kontaOsc = 0;
            int multOsc = 0;
            while (kontaOsc < 3) {
                multOsc += oscila[i + kontaOsc];
                kontaOsc++;
            }
            if (multOsc == 3)
                alarmOscila = 1;
        }

        if (alarmOscila == 1 && state.arq.desligaPenalizaDT == 0)
            state.dt /= 10.;
    }
}

double valveRestrictedTimeStep(const TransientStepState &state, int i, double dtaux) {
    int celpos;
    double valveTimeStep = state.celula[0].dt;
    if (i == 0)
        celpos = state.arq.master1.posic;
    else
        celpos = state.arq.valv[i - 1].posicP;
    if (state.valveAreaRatiosAfterUpdate[i] < state.valveAreaRatiosBeforeUpdate[i] && (state.valveAreaRatiosAfterUpdate[i] <= 1.1 * state.arq.master1.razareaativ && state.valveAreaRatiosAfterUpdate[i] >= 1e-3 * state.arq.master1.razareaativ)) {
        if (state.celula[celpos].alf < 0.05) {
            if (state.celula[celpos].alf < 0.01)
                state.momentoDesesp += 1.5;
            else
                state.momentoDesesp = 1;
            if (state.momentoDesesp < 1.)
                state.momentoDesesp = 1.;
            state.celula[celpos].fontemassGL += state.momentoDesesp * 10000 * state.celula[celpos].flui.Deng * kAirDensityAtStandardConditions / units::kSecondsPerDay;
            state.celula[celpos - 1].fontemassGR = state.celula[celpos].fontemassGL;
        }
        if (state.celula[celpos].alf < 0.5)
            state.masterCriticalRatio[i] = 0.01;
    } else
        state.momentoDesesp = 0.;
    if (state.valveAreaRatiosAfterUpdate[i] < state.valveAreaRatiosBeforeUpdate[i] && (state.valveAreaRatiosAfterUpdate[i] <= 1.1 * state.arq.master1.razareaativ && state.valveAreaRatiosAfterUpdate[i] >= state.masterCriticalRatio[i] * state.arq.master1.razareaativ)) {
        double raz = 20.;
        if (state.celula[celpos].alf < 0.5)
            raz = 40.;
        valveTimeStep = dtaux;
        if (valveTimeStep > 1)
            valveTimeStep = 1.;
        if (state.celula[celpos].alf < 0.5)
            valveTimeStep = 0.1 + 0.9 * (state.celula[celpos].alf) / 0.5;
        valveTimeStep /= raz;
        state.reinicia = -1;
    }
    return valveTimeStep;
}

void updateOutletVoidFraction(const TransientStepState &state, int i, double alfrev) {
    if (((*state.vg1dSP).chaverede == 0 || state.noextremo == 1 || (*state.vg1dSP).chaveRedeParalela == 1)) {
        if (state.masChkSup == 0 || state.celula[state.ncel].Mliqini > 0)
            state.celula[i].alf = state.celula[i - 1].alf;
        else
            state.celula[i].avancalf(state.reinicia, state.ncel);
    } else {
        if (state.celula[state.ncel].Mliqini > 0)
            state.celula[i].alf = state.celula[i - 1].alf;
        else if (state.masChkSup == 0 && state.arq.chkv == 0)
            state.celula[i].alf = alfrev;
        else
            state.celula[i].avancalf(state.reinicia, state.ncel);
    }
}

void updateOutletComplementaryFraction(const TransientStepState &state, int i) {
    if (((*state.vg1dSP).chaverede == 0 || state.noextremo == 1 || (*state.vg1dSP).chaveRedeParalela == 1)) {
        if (state.masChkSup == 0 || state.celula[state.ncel].Mliqini > 0)
            state.celula[i].bet = state.celula[i - 1].bet;
        else
            state.celula[i].avancbet(state.reinicia, state.ncel);
    } else {
        if (state.masChkSup == 1)
            state.celula[i].avancbet(state.reinicia, state.ncel);
        else if (state.arq.chkv == 1)
            state.celula[i].bet = state.celula[i - 1].bet;
    }
}

void preparePigFaceFractions(const TransientStepState &state) {
    if (state.arq.ConContEntrada == 0) {
        state.celula[0].betI = state.celula[0].bet;
        state.celula[0].betLI = state.celula[0].bet;
    } else {
        state.celula[0].betI = state.betaE;
        if ((state.celula[0].MC - state.celula[0].Mliqini) * 0 + state.celula[0].Mliqini < 0.)
            state.celula[0].betI = state.celula[0].betPigE;
        state.celula[0].betLI = state.celula[0].betI;
    }
    for (int i = 1; i <= state.ncel; i++) {
        state.celula[i].betI = state.celula[i].betPigE;
        if (state.celula[i].QL > 0.)
            state.celula[i].betI = state.celula[i - 1].betPigD;
        state.celula[i - 1].betRI = state.celula[i].betI;
        if (i < state.ncel)
            state.celula[i + 1].betLI = state.celula[i].betI;
    }
}

double surfaceChokeGasMassFraction(const TransientStepState &state, double alfSup, double betSup,
                                   double massgas, double masentrada, const OutletDensities &densities,
                                   double propertyPressure, double chokeInletPressure) {
    const Cel &outlet = state.celula[state.ncel];
    double tit;
    if (state.chokeSup.modoTitulo == 2) {
        if ((massgas >= 0 && state.celula[state.ncel - 1].MliqiniR <= 0) || (massgas < 0 && state.celula[state.ncel - 1].MliqiniR == 0))
            tit = 1.;
        else if (massgas <= 0 && state.celula[state.ncel - 1].MliqiniR > 0)
            tit = 0.;
        else if (masentrada < 0) {
            tit = 1.;
        } else if (fabs(masentrada) < 1e-15)
            tit = inSituGasMassFraction(outlet, alfSup, propertyPressure, densities.romix);
        else
            tit = flowQuality(massgas, masentrada);
        if (tit == 0 && alfSup > 0.05)
            tit = inSituGasMassFraction(outlet, alfSup, propertyPressure, densities.romix);
    } else if (state.chokeSup.modoTitulo == 1) {
        tit = inSituGasMassFraction(outlet, alfSup, propertyPressure, densities.romix);
    } else if (alfSup > 1. - 1e-9) {
        tit = 1.;
    } else if (alfSup < 1e-9) {
        tit = 0.;
    } else {
        double titBeta = (1 - betSup) * densities.rholp / densities.rholmix;
        double titH = outlet.flui.FracMassHidra(propertyPressure, outlet.temp);
        if (titBeta > 1e-9) {
            tit = titH / (titH + (1. - titH) / titBeta);
        } else {
            tit = alfSup * outlet.flui.MasEspGas(propertyPressure, outlet.temp);
            tit = tit / (tit + (1 - alfSup) * densities.rholc);
        }
    }
    if (tit > 1)
        tit = 1;
    if (chokeInletPressure < state.pGSup)
        tit = 1.;
    return tit;
}

bool currentOutletUsesPressureDrop(const TransientStepState &state, double tit,
                                   double delp, double masentrada, double maxSup) {
    double difdelp = state.presfim - state.pGSup;
    return ((tit < 1e-7 && surfaceChokeIsOpen(state)) ||
         (tit < 0.01 && surfaceChokeIsOpen(state) &&
          fabs(difdelp) / delp < 1.2 && fabs(difdelp) / delp > 0.8 &&
          ((fabs(maxSup) > 0 && fabs((masentrada - maxSup) / maxSup) < 0.2) ||
           (fabs(masentrada) > 0 && fabs((masentrada - maxSup) / masentrada) < 0.2))));
}

bool currentOutletCanRemainOpen(const TransientStepState &state, double delp) {
    return surfaceChokeIsOpen(state) &&
            ((((*state.vg1dSP).lixo5 - 2 * state.arq.dtmax > state.tMedMov || state.arq.perm == 2) &&
              fabs(state.presMedMov - state.pGSup) / state.presMedMov < 0.05 && fabs(state.jMedMov) < 0.5) ||
             (((*state.vg1dSP).lixo5 - 2 * state.arq.dtmax > state.tMedMov || state.arq.perm == 2) &&
              fabs(state.presMedMov - state.pGSup) < (0.05 * state.pGSup) && fabs(state.jMedMov) < 5. && delp < 0.01 * state.pGSup) ||
             (((*state.vg1dSP).lixo5 - 2 * state.arq.dtmax > state.tMedMov || state.arq.perm == 2) && (state.pGSup - state.presMedMov) / state.presMedMov > 0.001 && state.arq.chkv == 0) || (fabs(delp) < 0.1 && (state.presfim - state.pGSup) / state.presfim < 0.05 && state.arq.chkv == 0));
}

bool bufferedOutletUsesPressureDrop(const TransientStepState &state, double tit,
                                    double delp, double masentrada, double maxSup) {
    double difdelp = fabs(fabs(state.celula[state.ncel].presBuf - state.pGSup) - delp);
    return ((tit < 1e-7 && surfaceChokeIsOpen(state)) ||
         (tit < 0.01 && surfaceChokeIsOpen(state) &&
          difdelp / delp < 0.2 &&
          ((fabs(maxSup) > 0 && fabs((masentrada - maxSup) / maxSup) < 0.2) ||
           (fabs(masentrada) > 0 && fabs((masentrada - maxSup) / masentrada) < 0.2))));
}

void updateBufferedNetworkSources(const TransientStepState &state, double betRev) {
    double sinal;
    if (state.arq.chkv == 0 || state.celula[state.ncel - 1].MRBuf > 0.)
        sinal = 1.;
    else
        sinal = 0.;
    double betloc;
    if ((state.celula[state.ncel - 1].MRBuf - state.celula[state.ncel - 1].MliqiniRBuf) * 0 + 1 * state.celula[state.ncel - 1].MliqiniRBuf > 0.)
        betloc = state.celula[state.ncel - 1].bet;
    else
        betloc = betRev;
    double rhomistBuf = betloc *
                            state.celula[state.ncel - 1].fluicol.MasEspFlu(state.celula[state.ncel].presBuf, state.celula[state.ncel].temp) +
                        (1. - betloc) * state.celula[state.ncel - 1].flui.MasEspLiq(state.celula[state.ncel].presBuf, state.celula[state.ncel].temp);
    double QLbuf = state.celula[state.ncel - 1].MliqiniRBuf / rhomistBuf;

    state.fontemassCRBuf = -sinal * QLbuf * (betloc)*state.celula[state.ncel - 1].rcC;
    state.fontemassPRBuf = -sinal * (state.celula[state.ncel - 1].MliqiniRBuf + state.fontemassCRBuf);
    state.fontemassGRBuf = -sinal * (state.celula[state.ncel - 1].MRBuf - state.celula[state.ncel - 1].MliqiniRBuf);
}

void prepareCouplingModelFlags(const TransientSolveState &state, int celpos) {
    if (state.step.modeloCompleto == 0) {
        for (int i = 0; i <= state.step.ncel; i++)
            state.step.celula[i].m2d = 0.;
    } else {
        for (int i = 0; i <= state.step.ncel; i++) {
            double razDp = 0.1;
            double razDT = 1;
            if ((fabs(state.step.celula[i].dpdtIni) / state.step.celula[i].pres < razDp) && fabs(state.step.celula[i].dTdtIni) < razDT) {
                if (state.TransMassModel == 0)
                    state.step.celula[i].m2d = 1.;
                else
                    state.step.celula[i].m2d = 0.;
                state.step.celula[i].mudaDT = 1.;
            } else {
                state.step.celula[i].m2d = 0.;
                state.step.celula[i].mudaDT = 0.;
            }
        }
    }
    if (state.step.arq.estabCol == 1) {
        for (int i = 0; i <= celpos; i++) {
            state.step.celula[i].m2d = 0.;
            state.step.celula[i].mudaDT = 0.;
            state.step.celula[i].estabCol = 1;
        }
    }
}

void restartCouplingFractions(const TransientSolveState &state, const TransientDependencies &dependencies, int kontaAcop,
                              double alfRev, double betRev) {
    if (state.step.reinicia == -1) {
        restartFractionEvolutionInitial(state.step);
        for (int i = 0; i <= state.step.ncel; i++) {
            if (state.step.celula[i].acsr.tipo == kAccessoryRadialPorous) {
                state.step.celula[i].acsr.radialPoro.reavaliaDT(state.step.dt);
            } else if (state.step.celula[i].acsr.tipo == kAccessoryPorous2D) {
                state.step.celula[i].acsr.poroso2D.reavaliaDT(state.step.dt);
            }
        }
        for (int i = 0; i <= state.step.ncel; i++) {
            if (state.step.celula[i].acsr.tipo == kAccessoryRadialPorous) {
                state.step.celula[i].acsr.radialPoro.reiniciaEvoluiSW(state.step.dt);
            }
            if (state.step.celula[i].acsr.tipo == kAccessoryPorous2D) {
                state.step.celula[i].acsr.poroso2D.reiniciaEvoluiSW(state.step.dt);
            }
        }
        state.step.dtauxFinal = state.step.dt;
        restartFractionEvolution(state.step, dependencies.gasLift, dependencies.thermal);
        evolveFractions(state.step, alfRev, betRev, kontaAcop);
        state.step.reinicia = 0;
        for (int i = 0; i <= state.step.ncel; i++) {
            if (state.step.celula[i].acsr.tipo == kAccessoryRadialPorous) {
                state.step.celula[i].acsr.radialPoro.avancoSWcorrec();
            } else if (state.step.celula[i].acsr.tipo == kAccessoryPorous2D) {
                state.step.celula[i].acsr.poroso2D.avancoSWcorrec();
            }
        }
        thermal::restartAxisymmetricThermalField(dependencies.thermal);
    }
}

void restoreIntermediateCouplingState(const TransientSolveState &state, int kontaAcop,
                                      double gasMassSource, double liquidMassSource,
                                      double complementaryMassSource) {
    if (kontaAcop != 1 * state.step.modeloCompleto) {
        for (int i = 0; i <= state.step.ncel; i++) {
            state.step.celula[i].FeiticoDoTempo2();
            if (state.step.celula[i].acsr.tipo == kAccessoryRadialPorous) {
                state.step.celula[i].acsr.radialPoro.FeiticoDoTempoSW();
            } else if (state.step.celula[i].acsr.tipo == kAccessoryPorous2D) {
                state.step.celula[i].acsr.poroso2D.FeiticoDoTempoSW();
            }
        }

        state.step.celula[state.step.ncel].fontemassCR = complementaryMassSource;
        state.step.celula[state.step.ncel].fontemassLR = liquidMassSource;
        state.step.celula[state.step.ncel].fontemassGR = gasMassSource;

        state.step.aberto = state.step.abertoini;
        state.step.tempoaberto = state.tempoabertoini;
    }
}

int prepareCouplingMode(const TransientStepState &state, int explicitScheme) {
    for (int i = 0; i <= state.arq.nvalv; i++)
        state.masterCriticalRatio[i] = 0.5;
    captureValveAreaRatios(state, state.valveAreaRatiosAfterUpdate);
    for (int i = 0; i <= state.arq.nvalv; i++)
        if (state.valveAreaRatiosAfterUpdate[i] != state.valveAreaRatiosBeforeUpdate[i])
            state.modeloCompleto = 0;
    TimeStepPolicies::apply<TimeStepHook::AfterValveOpenings>(
        {state, kOutsideCouplingLoop, explicitScheme});
    if (state.modeloCompleto == 0)
        state.arq.cicloAcopTerm = 0;
    else
        state.arq.cicloAcopTerm = 1;
    return state.arq.cicloAcopTerm;
}

double advanceStandaloneTransientStep(const TransientSolveState &state,
                                      const TransientDependencies &dependencies,
                                      double titRev, double reverseVoidFraction,
                                      double reverseLiquidFraction) {
    dependencies.hydrates();

    if (state.step.arq.flashCompleto == 2 && (*state.step.vg1dSP).lixo5 < 1e-15 && state.step.arq.miniTabAtraso > 0) {
        refreshFluidMiniTable(state.step);
    }

    if ((*state.step.vg1dSP).lixo5 < 1e-15) {
        updateValveBoxStates(state.step);
        for (int i = 0; i < state.step.arq.nCelUnit; i++)
            state.kontaTempoCelUni[i] = 1;
        for (int i = 0; i < state.step.arq.ntendp; i++) {
            state.step.arq.imprimeTrend(state.step.celula, state.MatTrendP[i], (*state.step.vg1dSP).lixo5, i, state.ntrend[i]);
        }
        thermal::updateDistributedMassTransfer(dependencies.thermal, dependencies.thermalDependencies);
    }

    int explicitScheme = 0;
    state.step.modeloCompleto = state.step.arq.correcaoMassaEspLiq;
    state.step.arq.atualizaSonico((*state.step.vg1dSP).lixo5, explicitScheme);
    computeTimeStep(state.step, explicitScheme);
    state.step.dtauxCFL = state.step.dt;
    state.step.dtauxFinal = state.step.dt;

    state.step.reinicia = 0;
    const int masterValveCell = state.step.arq.master1.posic;
    captureValveAreaRatios(state.step, state.step.valveAreaRatiosBeforeUpdate);

    double velmaxdesc = 0.;
    if (state.step.arq.controDesc == 1)
        velmaxdesc = gaslift::searchUnloadingInjectionPressure(dependencies.gasLift);
    thermal::advanceAxisymmetricThermalField(dependencies.thermal);
    gaslift::solveGasLine(dependencies.gasLift, dependencies.thermal);
    state.pGSupIni = state.step.pGSup;
    state.step.arq.atualiza(state.noinicial, state.step.noextremo, state.derivaAnel, state.step.chokeSup, state.chokeInj, state.step.celula, state.step.celulaG, state.step.pGSup,
                 state.temperatura, state.presiniG, state.tempiniG,
                 state.step.presE, state.step.tempE, state.step.titE, state.step.betaE, (*state.step.vg1dSP).lixo5, state.step.dt);
    refreshInletCondition(state.step);

    const int maximumThermalCouplingCycle = prepareCouplingMode(state.step, explicitScheme);
    state.step.abertoini = state.step.aberto;
    state.tempoabertoini = state.step.tempoaberto;
    for (int couplingIteration = 0; couplingIteration <= state.step.modeloCompleto; couplingIteration++) {
        advanceCouplingIteration(state, dependencies, couplingIteration, masterValveCell, explicitScheme,
                                 maximumThermalCouplingCycle, titRev, reverseVoidFraction,
                                 reverseLiquidFraction);
    }

    if (state.step.modeloCompleto == 0 || state.step.arq.cicloAcopTerm == 0) {
        for (int cycle = 0; cycle <= maximumThermalCouplingCycle; cycle++) {
            thermal::advanceTransientEnergy(dependencies.thermal, state.step, cycle, maximumThermalCouplingCycle);
        }
    }
    return velmaxdesc;
}

void finalizeBuriedPipeConduction(const TransientStepState &state) {
    for (int cellIndex = 0; cellIndex <= state.ncel; cellIndex++) {
        if (state.celula[cellIndex].calor.difus2D == 1)
            state.celula[cellIndex].calor.poisson2D.finalizaPassoTransiente(state.dt, state.indTramo);
    }
}

void finalizeTransientCellState(const TransientSolveState &state, const TransientDependencies &dependencies, const ProFlu *fluiRev) {
    if (state.poisson3D.itera > 7) {
        state.poisson3D.penalizaDt = 20;
    }

    for (int i = 1; i <= state.step.ncel; i++) {
        state.step.celula[i].dTdt = 0.;
        state.step.celula[i].dTdtL = 0.;
        if (state.step.modeloCompleto == 0 || state.step.celula[i].estabCol == 1) {
            state.step.celula[i].dTdtIni = 0.;
            state.step.celula[i].d2pdt2 = 0.;
        }
    }

    if (state.step.arq.modoParafina == 1)
        evaluateWaxDeposition(state.step);

    storePreviousSources(state.step);
    thermal::updateDistributedMassTransfer(dependencies.thermal, dependencies.thermalDependencies);

    state.step.presfim = state.step.celula[state.step.ncel].pres;
    if (state.step.arq.lingas > 0 && state.networkCoupled == 1)
        gaslift::connectTubing(dependencies.gasLift);

    if (state.step.arq.flashCompleto == 2) {
        for (int i = 0; i < state.step.ncel; i++) {
            state.step.celula[i].nMolIni = state.step.celula[i].nMol;
        }
    }
    storePreviousFractionsAndMovePigs(state.step);
    if ((state.trackRGO > 0 || state.trackDeng > 0) && state.step.arq.flashCompleto != 2)
        fluidtracking::transportBlackOilProperties(dependencies.fluidTracking, reverseFlowFluid(fluiRev));
    if (state.step.arq.flashCompleto == 2) {
        fluidtracking::transportPhaseMolarFractions(dependencies.fluidTracking, reverseFlowFluid(fluiRev));
        state.kontaRenovaComp++;
        if (state.kontaRenovaComp == state.step.arq.miniTabAtraso + 1 && state.step.arq.miniTabAtraso > 0) {
            generateFluidMiniTables(state.step);
            state.kontaRenovaComp = 0;
        }
    }
    cacheCellAndFaceDensities(state.step);
    updateValveBoxStates(state.step);
}

void updateTransientMovingMeans(const TransientSolveState &state) {
    state.tVet.push_back(state.step.dt);
    state.presVet.push_back(state.step.presfim * state.step.dt);
    double jtemporario = state.step.celula[state.step.ncel - 1].Mliqini / (state.step.celula[state.step.ncel - 1].duto.area * ((1. - state.step.celula[state.step.ncel - 1].bet) * state.step.celula[state.step.ncel - 1].rpC + state.step.celula[state.step.ncel - 1].bet * state.step.celula[state.step.ncel - 1].rcC));
    jtemporario += (state.step.celula[state.step.ncel - 1].MC - state.step.celula[state.step.ncel - 1].Mliqini) / (state.step.celula[state.step.ncel - 1].duto.area * state.step.celula[state.step.ncel - 1].flui.MasEspGas(state.step.celula[state.step.ncel - 1].pres, state.step.celula[state.step.ncel - 1].temp));
    state.jVet.push_back(jtemporario * state.step.dt);
    state.alfVet.push_back(state.step.celula[state.step.ncel - 1].alf * state.step.dt);
    state.ktMedMov += state.step.dt;
    state.pTotal += state.step.presfim * state.step.dt;
    state.jTotal += jtemporario * state.step.dt;
    state.alfTotal += state.step.celula[state.step.ncel - 1].alf * state.step.dt;
    if ((*state.step.vg1dSP).lixo5 > state.step.tMedMov) {
        state.pTotal -= state.presVet.front();
        state.presVet.erase(state.presVet.begin());
        state.jTotal -= state.jVet.front();
        state.jVet.erase(state.jVet.begin());
        state.alfTotal -= state.alfVet.front();
        state.alfVet.erase(state.alfVet.begin());
        state.ktMedMov -= state.tVet.front();
        state.tVet.erase(state.tVet.begin());
        state.step.presMedMov = state.pTotal / state.ktMedMov;
        state.step.jMedMov = state.jTotal / state.ktMedMov;
        state.alfMedMov = state.alfTotal / state.ktMedMov;
    }
}

void updateActivePigState(const TransientStepState &state, int i) {
    state.indpigP++;
    int ipig = state.celula[i].indpig;
    state.celula[i].DelPig = state.arq.pig[ipig].delpres;
    state.celula[i].RazAreaPig = state.arq.pig[ipig].razarea;
    state.celula[i].cdpig = state.arq.pig[ipig].cdPig;
    double AC = state.celula[i].duto.area;
    double jL = (state.celula[i].QL + state.celula[i].QG) / AC;
    double jR;
    if (i < state.ncel)
        jR = (state.celula[i + 1].QL + state.celula[i + 1].QG) / AC;
    else
        jR = (state.celula[i].QL + state.celula[i].QG) / AC;
    state.celula[i].velPigini = state.celula[i].velPig;
    state.celula[i].velPig = jL * state.celula[i].razPig + jR * (1. - state.celula[i].razPig) - state.celula[i].VazaPig / AC;
    for (int j = 0; j < state.scheduledPigCount; j++) {
        if (state.receb[j] == i) {
            state.celula[i].velPig = 0.;
            state.celula[i].estadoPig = 0;
            state.celula[i].razPig = 0.;
            state.celula[i].razPigini = 0.;
            state.celula[i].alfPigDini = state.celula[i].alf;
            state.celula[i].betPigDini = state.celula[i].bet;
            state.celula[i].alfPigEini = state.celula[i].alf;
            state.celula[i].betPigEini = state.celula[i].bet;
            state.celula[i].alfPigD = state.celula[i].alf;
            state.celula[i].betPigD = state.celula[i].bet;
            state.celula[i].alfPigE = state.celula[i].alf;
            state.celula[i].betPigE = state.celula[i].bet;
            if (i > 0)
                state.celula[i - 1].alfPigER = state.celula[i].alfPigE;
            if (i == state.ncel)
                state.celula[i].alfPigER = state.celula[i].alf;

            state.indpigP--;
        }
    }
}

void fillMiniTableCorner(const TransientStepState &state, ProFlu &fluC, ProFlu &flui,
                         int pressureIndex, int j) {
    const double &pressure = pressureIndex == 0 ? flui.miniTabDin.pmin : flui.miniTabDin.pmax;
    const double &temperature = j == 0 ? flui.miniTabDin.tmin : flui.miniTabDin.tmax;
    if (fluC.dCalculatedBeta > 0. && fluC.dCalculatedBeta < 1.)
        fluC.atualizaPropComp(pressure, temperature,
                              fluC.dCalculatedBeta, fluC.oCalculatedLiqComposition,
                              fluC.oCalculatedVapComposition, state.arq.pocinjec);
    else
        fluC.atualizaPropComp(pressure, temperature, -1, NULL, NULL, state.arq.pocinjec);
    flui.miniTabDin.rholF[pressureIndex][j] =
        fluC.MasEspoleo(pressure, temperature);
    flui.miniTabDin.rhogF[pressureIndex][j] =
        fluC.MasEspGas(pressure, temperature);
    flui.miniTabDin.DrhogDpF[pressureIndex][j] =
        fluC.drhodp(pressure, temperature);
    flui.miniTabDin.DrholDtF[pressureIndex][j] =
        fluC.DrholDT(pressure, temperature);
    flui.miniTabDin.DrhogDtF[pressureIndex][j] =
        fluC.drhodt(pressure, temperature);
    flui.miniTabDin.valBO[pressureIndex][j] =
        fluC.BOFunc(pressure, temperature);
    flui.miniTabDin.valZ[pressureIndex][j] =
        fluC.Zdran(pressure, temperature);
    flui.miniTabDin.valdZdT[pressureIndex][j] =
        fluC.DZDT(pressure, temperature);
    flui.miniTabDin.valdZdP[pressureIndex][j] =
        fluC.DZDP(pressure, temperature);
    flui.miniTabDin.tit[pressureIndex][j] =
        fluC.FracMass(pressure, temperature);
    flui.miniTabDin.rs[pressureIndex][j] =
        fluC.RS(pressure, temperature);
    flui.miniTabDin.cplF[pressureIndex][j] =
        fluC.CalorLiq(pressure, temperature);
    flui.miniTabDin.cpgF[pressureIndex][j] =
        fluC.CalorGas(pressure, temperature);
    flui.miniTabDin.HlF[pressureIndex][j] =
        fluC.EntalpLiq(pressure, temperature);
    flui.miniTabDin.HgF[pressureIndex][j] =
        fluC.EntalpGas(pressure, temperature);
}

void supplyAbsentGasProperties(ProFlu &flui, const std::pair<double, int> (&titVec)[4]) {
    if(titVec[0].first<1e-3){
        int busca=1;
        while(busca<4 && titVec[busca].first<1e-3)busca++;
        if(busca<4){
            const int jtroca = titVec[busca].second / 2;
            const int ktroca = titVec[busca].second % 2;
            for(int j=0;j<2;j++){
                for(int k=0;k<2;k++){
                    if(flui.miniTabDin.tit[j][k]<1e-3){
                        flui.miniTabDin.rhogF[j][k]=flui.miniTabDin.rhogF[jtroca][ktroca];
                        flui.miniTabDin.DrhogDpF[j][k]=flui.miniTabDin.DrhogDpF[jtroca][ktroca];
                        flui.miniTabDin.DrhogDtF[j][k]=flui.miniTabDin.DrhogDtF[jtroca][ktroca];
                        flui.miniTabDin.valZ[j][k]=flui.miniTabDin.valZ[jtroca][ktroca];
                        flui.miniTabDin.valdZdT[j][k]=flui.miniTabDin.valdZdT[jtroca][ktroca];
                        flui.miniTabDin.valdZdP[j][k]=flui.miniTabDin.valdZdP[jtroca][ktroca];
                        flui.miniTabDin.cpgF[j][k]=flui.miniTabDin.cpgF[jtroca][ktroca];
                        flui.miniTabDin.HgF[j][k]=flui.miniTabDin.HgF[jtroca][ktroca];
                    }
                }
            }
        }
    }
}

void supplyAbsentLiquidProperties(ProFlu &flui, const std::pair<double, int> (&titVec)[4]) {
    if(titVec[3].first>1.-1e-3){
        int busca=2;
        while(busca>=0 && titVec[busca].first>1.-1e-3)busca--;
        if(busca>=0){
            const int jtroca = titVec[busca].second / 2;
            const int ktroca = titVec[busca].second % 2;
            for(int j=0;j<2;j++){
                for(int k=0;k<2;k++){
                    if(flui.miniTabDin.tit[j][k]>1.-1e-3){
                        flui.miniTabDin.rholF[j][k]=flui.miniTabDin.rholF[jtroca][ktroca];
                        flui.miniTabDin.valBO[j][k]=flui.miniTabDin.valBO[jtroca][ktroca];
                        flui.miniTabDin.DrholDtF[j][k]=flui.miniTabDin.DrholDtF[jtroca][ktroca];
                        flui.miniTabDin.rs[j][k]=flui.miniTabDin.rs[jtroca][ktroca];
                        flui.miniTabDin.cplF[j][k]=flui.miniTabDin.cplF[jtroca][ktroca];
                        flui.miniTabDin.HlF[j][k]=flui.miniTabDin.HlF[jtroca][ktroca];
                    }
                }
            }
        }
    }
}

void refreshAccessoryFluidMiniTable(const TransientStepState &state, int i, ProFlu &accessoryFluid) {
    accessoryFluid.miniTabDin.pmax = state.celula[i].flui.miniTabDin.pmax;
    accessoryFluid.miniTabDin.pmin = state.celula[i].flui.miniTabDin.pmin;
    accessoryFluid.miniTabDin.tmax = state.celula[i].flui.miniTabDin.tmax;
    accessoryFluid.miniTabDin.tmin = state.celula[i].flui.miniTabDin.tmin;
    accessoryFluid.atualizaPropCompStandard();
    if (accessoryFluid.dCalculatedBeta > 0. && accessoryFluid.dCalculatedBeta < 1.)
        accessoryFluid.atualizaPropComp(state.celula[i].pres, state.celula[i].temp,
                                                       accessoryFluid.dCalculatedBeta, accessoryFluid.oCalculatedLiqComposition,
                                                       accessoryFluid.oCalculatedVapComposition, state.arq.pocinjec);
    else
        accessoryFluid.atualizaPropComp(state.celula[i].pres, state.celula[i].temp, -1, NULL, NULL, state.arq.pocinjec);
    if(state.arq.miniTabAtraso > 0)fillFluidMiniTable(state, accessoryFluid);
}

void refreshCompositionalInletQuality(const TransientStepState &state) {
    const Cel &inletCell = state.celula[0];
    (void)inletCell.flui.MasEspGas(state.presE, state.tempE);
    const double rl = inletCell.flui.MasEspLiq(state.presE, state.tempE);
    const double baseFluidGasMassFraction = inletCell.flui.FracMassHidra(state.presE, state.tempE);
    (void)inletCell.fluicol.MasEspFlu(1.01, 20.);
    const double rc = inletCell.fluicol.MasEspFlu(state.presE, state.tempE);
    const double mixtureLiquidDensity =
        state.betaE * rc +
        (1. - state.betaE) * rl;
    const double gasMassPerLiquidVolume =
        ((1. - state.betaE) * rl * baseFluidGasMassFraction /
         (1. - baseFluidGasMassFraction));
    state.titE = gasMassPerLiquidVolume / (mixtureLiquidDensity + gasMassPerLiquidVolume);
}

void refreshGasInletFractions(const TransientStepState &state) {
    const Cel &inletCell = state.celula[0];
    const double standardGasDensity = inletCell.flui.Deng * kAirDensityAtStandardConditions;
    const double rg = inletCell.flui.MasEspGas(state.presE, state.tempE);
    const double oilDensity = inletCell.flui.MasEspoleo(state.presE, state.tempE);
    const double hydrocarbonGasMassFraction = inletCell.flui.FracMass(state.presE, state.tempE);
    const double standardComplementaryDensity = inletCell.fluicol.MasEspFlu(1.01, 20.);
    const double rc = inletCell.fluicol.MasEspFlu(state.presE, state.tempE);
    const double complementaryRatioTerm =
        (standardComplementaryDensity / rc) * (rg / standardGasDensity) *
        state.arq.CCPres.bet[0] / hydrocarbonGasMassFraction;
    const double liquidToGasVolumeRatio =
        (rg / oilDensity) * (1 - hydrocarbonGasMassFraction) / hydrocarbonGasMassFraction;
    const double updatedInletQuality =
        rg / (((1. - hydrocarbonGasMassFraction) / hydrocarbonGasMassFraction) * (rg / oilDensity) +
                      rg + complementaryRatioTerm);
    state.titE = updatedInletQuality;
    state.betaE = complementaryRatioTerm / (liquidToGasVolumeRatio + complementaryRatioTerm);
}

}  // namespace

void updateInteriorCell(const TransientStepState &state, int i, int expli) {
    state.celula[i].presini = state.celula[i].pres;
    state.celula[i].pres = state.productionSolution[2 * i + 1];
    if (isnan(state.celula[i].pres))
        NumError("Pressao na linha com valor NaN");
    state.celula[i].d2pdt2 = state.celula[i].dpdt;
    state.celula[i].dpdt = 0. * (state.celula[i].pres - state.celula[i].presini) / state.celula[i].dt;
    state.celula[i].MCini = state.celula[i].MC;
    state.celula[i].MC = state.productionSolution[2 * i];
    if (isnan(state.celula[i].MC))
        NumError("Vazao massica da mistura na linha com valor NaN");
    state.celula[i + 1].presLini = state.celula[i + 1].presL;
    state.celula[i - 1].presRini = state.celula[i - 1].presR;
    state.celula[i + 1].presL = state.celula[i - 1].presR = state.celula[i].pres;
    state.celula[i + 1].MLini = state.celula[i + 1].ML;
    state.celula[i - 1].MRini = state.celula[i - 1].MR;
    state.celula[i + 1].ML = state.celula[i - 1].MR = state.celula[i].MC;
    if (i <= state.ncel - 2) {
        state.celula[i + 1].presLL = state.celula[i - 1].pres;
        state.celula[i + 1].MLL = state.celula[i - 1].MC;
    }

    state.celula[i].Mliqini0 = state.celula[i].Mliqini;
    state.celula[i].Mliqini = state.celula[i].term1 * state.celula[i].MC + state.celula[i].term2;
    state.celula[i + 1].MliqiniL0 = state.celula[i + 1].MliqiniL;
    state.celula[i - 1].MliqiniR0 = state.celula[i - 1].MliqiniR;
    state.celula[i + 1].MliqiniL = state.celula[i - 1].MliqiniR = state.celula[i].Mliqini;

    double area = updateInteriorAuxiliaryPressure(state, i);

    updateInteriorVolumeFlows(state, i, area);

}

void updateFirstCell(const TransientStepState &state, int i, int expli) {
    state.celula[0].presini = state.celula[0].pres;
    state.celula[0].pres = state.productionSolution[1];
    state.celula[0].presLL = state.celula[0].pres;
    state.celula[0].ML = state.celula[0].MC;
    state.celula[0].MLL = state.celula[0].MC;
    state.celula[i].d2pdt2 = state.celula[i].dpdt;
    state.celula[i].dpdt = 0 * (state.celula[i].pres - state.celula[i].presini) / state.celula[i].dt;
    state.celula[0].presauxini = state.celula[0].presaux;
    state.celula[0].presaux = state.celula[0].pres;
    state.celula[0].dpresaux = 0.;
    state.celula[0].MCini = state.celula[0].MC;
    state.celula[0].MC = state.productionSolution[0];
    state.celula[1].presLini = state.celula[1].presL;
    state.celula[1].presL = state.celula[0].pres;
    state.celula[1].presLL = state.celula[0].pres;
    state.celula[1].MLini = state.celula[1].ML;
    state.celula[1].ML = state.celula[0].MC;
    state.celula[1].MLL = state.celula[0].MC;
    state.celula[0].Mliqini0 = state.celula[0].Mliqini;
    state.celula[0].Mliqini = state.celula[i].term1 * state.celula[i].MC + state.celula[i].term2;
    state.celula[1].MliqiniL0 = state.celula[1].MliqiniL;
    state.celula[1].MliqiniL = state.celula[0].Mliqini;

    state.celula[0].QLini = state.celula[0].QL;
    state.celula[0].QL = 0.;
    state.celula[1].QLLini = state.celula[1].QLL;
    state.celula[1].QLL = state.celula[0].QL;
    state.celula[0].QGini = state.celula[0].QG;
    state.celula[0].QG = 0.;

    if (state.arq.ConContEntrada > 0) {
        double rhogC = state.celula[i].flui.MasEspGas(state.presE, state.tempE);
        double rhopC = state.celula[i].flui.MasEspLiq(state.presE, state.tempE);
        double rhocC = state.celula[i].fluicol.MasEspFlu(state.presE, state.tempE);
        double rholC = rhopC * (1 - state.betaE) + rhocC * state.betaE;
        state.celula[0].QL = state.celula[0].Mliqini / rholC;
        state.celula[1].QLL = state.celula[0].QL;
        state.celula[0].QG = (state.celula[0].MC - state.celula[0].Mliqini) / rhogC;
    }
}

void updateLastCell(const TransientStepState &state, int i, int expli) {
    state.celula[i].presini = state.celula[i].pres;
    state.celula[state.ncel].pres = state.productionSolution[2 * state.ncel + 1];
    state.celula[i].d2pdt2 = state.celula[i].dpdt;
    state.celula[i].dpdt = 0 * (state.celula[i].pres - state.celula[i].presini) / state.celula[i].dt;
    state.celula[i].d2pdt2 = (state.celula[i].dpdt - state.celula[i].d2pdt2) / state.celula[i].dt;
    state.celula[state.ncel].MCini = state.celula[state.ncel].MC;
    state.celula[state.ncel].MC = state.productionSolution[2 * state.ncel];
    state.celula[state.ncel - 1].presRini = state.celula[state.ncel - 1].presR;
    state.celula[state.ncel - 1].presR = state.celula[state.ncel].pres;
    state.celula[state.ncel].presR = state.celula[state.ncel].pres;
    state.celula[state.ncel - 1].MRini = state.celula[state.ncel - 1].MR;
    state.celula[state.ncel - 1].MR = state.celula[state.ncel].MC;
    state.celula[state.ncel].MRini = state.celula[state.ncel].MR;
    state.celula[state.ncel].MR = state.celula[state.ncel].MC;

    state.celula[state.ncel].Mliqini0 = state.celula[state.ncel].Mliqini;
    state.celula[state.ncel].Mliqini = state.celula[state.ncel].term1 * state.celula[state.ncel].MC + state.celula[state.ncel].term2;
    state.celula[i - 1].MliqiniR0 = state.celula[i - 1].MliqiniR;
    state.celula[state.ncel - 1].MliqiniR = state.celula[state.ncel].Mliqini;
    state.celula[state.ncel].MliqiniR0 = state.celula[state.ncel].MliqiniR;
    state.celula[state.ncel].MliqiniR = state.celula[state.ncel].Mliqini;

    state.celula[state.ncel].QLini = state.celula[state.ncel].QL;
    state.celula[state.ncel].QGini = state.celula[state.ncel].QG;

    updateOutletAuxiliaryPressure(state, i);

    updateOutletVolumeFlows(state, i);

}

void updateCells(const TransientStepState &state, int expli) {
    for (int i = 0; i <= state.ncel; i++) {
        if (i != 0 && i != state.ncel) {
            updateInteriorCell(state, i, expli);
        } else if (i == 0) {
            updateFirstCell(state, i, expli);
        } else {
            updateLastCell(state, i, expli);
        }
    }
    for (int i = 0; i < state.ncel; i++) {
        state.celula[i].MRR = state.celula[i + 1].MR;
        state.celula[i].MliqiniRR = state.celula[i + 1].MliqiniR;
        state.celula[i].presRR = state.celula[i + 1].presR;
    }
    state.celula[state.ncel].MRR = state.celula[state.ncel].MR;
    state.celula[state.ncel].MliqiniRR = state.celula[state.ncel].MliqiniR;
    state.celula[state.ncel].presRR = state.celula[state.ncel].presR;
}

void updateFlowRates(const TransientStepState &state) {
    for (int i = 0; i <= state.ncel; i++) {
        if (i != 0 && i != state.ncel) {
            state.celula[i].Mliqini = state.celula[i].term1 * state.celula[i].MC + state.celula[i].term2;
            state.celula[i + 1].MliqiniL = state.celula[i - 1].MliqiniR = state.celula[i].Mliqini;

            double tmed = state.celula[i - 1].temp;
            if (state.celula[i].VTemper < 0.)
                tmed = state.celula[i].temp;
            ProFlu flud;
            if (state.celula[i].Mliqini < 0.)
                flud = state.celula[i].flui;
            else
                flud = state.celula[i - 1].flui;

            double betI;
            if (((state.celula[i].MC - state.celula[i].Mliqini) * 0 + 1 * state.celula[i].Mliqini) < 0)
                betI = state.celula[i].bet;
            else
                betI = state.celula[i].betL;

            const FacePhaseDensities densities = facePhaseDensitiesOf(state, i, flud, tmed, betI);
            double rhol = densities.liquid;
            double rg = densities.gas;
            state.celula[i].QL = state.celula[i].Mliqini / rhol;
            state.celula[i].QG = (state.celula[i].MC - state.celula[i].Mliqini) / rg;
            state.celula[i - 1].QLR = state.celula[i].QL;
            if (i < state.ncel) {
                state.celula[i + 1].QLL = state.celula[i].QL;
            }

        } else if (i == 0) {

            state.celula[0].Mliqini = state.celula[i].term1 * state.celula[i].MC + state.celula[i].term2;
            state.celula[1].MliqiniL = state.celula[0].Mliqini;

            if (state.arq.ConContEntrada > 0) {
                double rhogC = state.celula[i].flui.MasEspGas(state.presE, state.tempE);
                double rhopC = state.celula[i].flui.MasEspLiq(state.presE, state.tempE);
                double rhocC = state.celula[i].fluicol.MasEspFlu(state.presE, state.tempE);
                double rholC = rhopC * (1 - state.betaE) + rhocC * state.betaE;
                state.celula[0].QL = state.celula[0].Mliqini / rholC;
                state.celula[1].QLL = state.celula[0].QL;
                state.celula[0].QG = (state.celula[0].MC - state.celula[0].Mliqini) / rhogC;
            }
        } else {

            state.celula[state.ncel].Mliqini = state.celula[state.ncel].term1 * state.celula[state.ncel].MC + state.celula[state.ncel].term2;
            state.celula[state.ncel - 1].MliqiniR = state.celula[state.ncel].Mliqini;
            state.celula[state.ncel].MliqiniR = state.celula[state.ncel].Mliqini;

            double tmed = state.celula[i - 1].temp;
            if (state.celula[i].VTemper < 0.)
                tmed = state.celula[i].temp;

            ProFlu flud;
            if (state.celula[i].Mliqini < 0.)
                flud = state.celula[i].flui;
            else
                flud = state.celula[i - 1].flui;

            double betI;
            if (((state.celula[i].MC - state.celula[i].Mliqini) * 0.99 + 0.01 * state.celula[i].Mliqini) < 0)
                betI = state.celula[i].bet;
            else
                betI = state.celula[i].betL;

            const FacePhaseDensities densities = facePhaseDensitiesOf(state, i, flud, tmed, betI);
            double rhol = densities.liquid;
            double rg = densities.gas;

            state.celula[i].QL = state.celula[i].Mliqini / rhol;
            state.celula[i].QG = (state.celula[i].MC - state.celula[i].Mliqini) / rg;
            state.celula[i - 1].QLR = state.celula[i].QL;
        }
    }
}

void updateBufferFromSolution(const TransientStepState &state) {

    state.celula[0].presBuf = state.productionSolution[1];
    state.celula[0].presauxBuf = state.celula[0].presBuf;
    state.celula[0].MCBuf = state.productionSolution[0];
    state.celula[1].presLiniBuf = state.celula[1].presLBuf;
    state.celula[1].presLBuf = state.celula[0].presBuf;
    state.celula[1].MLBuf = state.celula[0].MCBuf;
    state.celula[0].MliqiniBuf = state.celula[0].term1 * state.celula[0].MCBuf + state.celula[0].term2;
    state.celula[1].MliqiniLBuf = state.celula[0].MliqiniBuf;

    int i = 1;
    state.celula[i].presBuf = state.productionSolution[2 * i + 1];
    state.celula[i].MCBuf = state.productionSolution[2 * i];
    state.celula[i + 1].presLiniBuf = state.celula[i + 1].presLBuf;
    state.celula[i + 1].presLBuf = state.celula[i - 1].presRBuf = state.celula[i].presBuf;
    state.celula[i - 1].MRiniBuf = state.celula[i - 1].MRBuf;
    state.celula[i + 1].MLBuf = state.celula[i - 1].MRBuf = state.celula[i].MCBuf;

    state.celula[i].MliqiniBuf = state.celula[i].term1 * state.celula[i].MCBuf + state.celula[i].term2;
    state.celula[i + 1].MliqiniLBuf = state.celula[i - 1].MliqiniRBuf = state.celula[i].MliqiniBuf;

    state.celula[state.ncel].presBuf = state.productionSolution[2 * state.ncel + 1];
    state.celula[state.ncel].MCBuf = state.productionSolution[2 * state.ncel];
    state.celula[state.ncel - 1].presRBuf = state.celula[state.ncel].presBuf;
    state.celula[state.ncel - 1].MRBuf = state.celula[state.ncel].MCBuf;
    state.celula[state.ncel].MRBuf = state.celula[state.ncel].MCBuf;

    state.celula[state.ncel].MliqiniBuf = state.celula[state.ncel].term1 * state.celula[state.ncel].MCBuf + state.celula[state.ncel].term2;
    state.celula[state.ncel - 1].MliqiniRBuf = state.celula[state.ncel].MliqiniBuf;
    state.celula[state.ncel].MliqiniRBuf = state.celula[state.ncel].MliqiniBuf;
}

void updateBufferFromCells(const TransientStepState &state) {

    state.celula[0].presBuf = state.celula[0].pres;
    state.celula[0].presauxBuf = state.celula[0].presaux;
    state.celula[0].MCBuf = state.celula[0].MC;
    state.celula[1].presLiniBuf = state.celula[1].presLini;
    state.celula[1].presLBuf = state.celula[1].presL;
    state.celula[1].MLBuf = state.celula[1].ML;
    state.celula[0].MliqiniBuf = state.celula[0].Mliqini;
    state.celula[1].MliqiniLBuf = state.celula[1].MliqiniL;

    int i = 1;
    state.celula[i].presBuf = state.celula[i].pres;
    state.celula[i].MCBuf = state.celula[i].MC;
    state.celula[i + 1].presLiniBuf = state.celula[i + 1].presLini;
    state.celula[i + 1].presLBuf = state.celula[i - 1].presRBuf = state.celula[i].pres;
    state.celula[i - 1].MRiniBuf = state.celula[i - 1].MR;
    state.celula[i + 1].MLBuf = state.celula[i - 1].MRBuf = state.celula[i].MC;

    state.celula[i].MliqiniBuf = state.celula[i].Mliqini;
    state.celula[i + 1].MliqiniLBuf = state.celula[i - 1].MliqiniRBuf = state.celula[i].Mliqini;

    state.celula[state.ncel].presBuf = state.celula[state.ncel].pres;
    state.celula[state.ncel].MCBuf = state.celula[state.ncel].MC;
    state.celula[state.ncel - 1].presRBuf = state.celula[state.ncel].pres;
    state.celula[state.ncel - 1].MRBuf = state.celula[state.ncel].MC;

    state.celula[state.ncel].MliqiniBuf = state.celula[state.ncel].Mliqini;
    state.celula[state.ncel - 1].MliqiniRBuf = state.celula[state.ncel].Mliqini;

    state.fontemassCRBuf = state.celula[state.ncel].fontemassCR;

    state.fontemassPRBuf = state.celula[state.ncel].fontemassLR;

    state.fontemassGRBuf = state.celula[state.ncel].fontemassGR;
}

bool surfaceChokeIsOpen(const TransientStepState &state) {
    return state.chokeSup.AreaGarg > (1e-3) * state.celula[state.ncel - 1].duto.area;
}

bool surfaceChokeIsShut(const TransientStepState &state) {
    return state.chokeSup.AreaGarg < (1e-3) * state.celula[state.ncel - 1].duto.area;
}

void applyOutletPressureCondition(const TransientStepState &state, [[maybe_unused]] double titRev, [[maybe_unused]] double alfRev, double betRev) {

    double tESup = state.celula[state.ncel].temp;
    double alfSup = state.celula[state.ncel].alf;
    double betSup = state.celula[state.ncel].bet;

    double masentrada = state.celula[state.ncel - 1].MR;
    double massgas = state.celula[state.ncel - 1].MR - state.celula[state.ncel - 1].MliqiniR;

    double rholp = state.celula[state.ncel].rpC;
    double rholc = state.celula[state.ncel].rcC;
    double rholmix = (1 - betSup) * rholp + betSup * rholc;
    double romix = alfSup * state.celula[state.ncel].rgC + (1 - alfSup) * rholmix;

    double tit = surfaceChokeGasMassFraction(state, alfSup, betSup, massgas, masentrada,
                                             {rholp, rholc, rholmix, romix}, state.celula[state.ncel].pres,
                                             state.presfim);

    romix = tit * (1. / state.celula[state.ncel].rgC) + (1 - tit) * (1. / rholmix);
    romix = 1 / romix;

    double masChk;

    double sinal = 1.;
    double pmon = state.presfim;

    double ypres = state.pGSup / state.presfim;
    if (surfaceChokeIsOpen(state) && ypres < 1.) {
        double cplM = (1. - betSup) * state.celula[state.ncel].flui.CalorLiq(state.presfim, tESup) +
                      betSup * state.celula[state.ncel].fluicol.CalorLiq(state.presfim, tESup);
        double jtlM = (1. - betSup) * state.celula[state.ncel].flui.JTL(state.presfim, tESup) - betSup / rholc;
        double cpg = state.celula[state.ncel].flui.CalorGas(state.presfim, tESup);
        double jtgM = state.celula[state.ncel].flui.JTG(state.presfim, tESup);
        state.arq.valTempChokeJus = tESup + ((1. - tit) * jtlM / cplM + tit * jtgM / cpg) * (state.pGSup - state.presfim) * 98066.52;
    }
    if (ypres > 1.) {
        if (state.arq.chkv == 0)
            sinal = -1.;
        else
            sinal = 0.;
        tit = 1.;
        pmon = state.pGSup;
        ypres = 1. / ypres;
    }

    masChk = state.chokeSup.vazmassSachd(ypres, pmon, tESup, alfSup, betSup, tit, state.celula[state.ncel - 1].flui,
                                   state.celula[state.ncel - 1].fluicol);
    double maxSup = state.chokeSup.vazmaxSachd(pmon, tESup, alfSup, betSup, tit, state.celula[state.ncel - 1].flui, state.celula[state.ncel - 1].fluicol);

    if (tit <= 0.01 || fabs(ypres) > fabs(state.chokeSup.razpres)) {
        maxSup = masChk;
    }
    if (surfaceChokeIsShut(state))
        maxSup = 0.;

    double sinal2 = 1.;
    pmon = state.presfim * 1.0001;
    ypres = state.pGSup / pmon;

    double rholp2 = state.celula[state.ncel].flui.MasEspLiq(pmon, state.celula[state.ncel].temp);
    double rholc2 = state.celula[state.ncel].fluicol.MasEspFlu(pmon, state.celula[state.ncel].temp);
    double rholmix2 = (1 - betSup) * rholp2 + betSup * rholc2;
    double romix2 = alfSup * state.celula[state.ncel].flui.MasEspGasComp(pmon, state.celula[state.ncel].temp) +
                    (1 - alfSup) * rholmix2;
    double tit2 = surfaceChokeGasMassFraction(state, alfSup, betSup, massgas, masentrada,
                                              {rholp2, rholc2, rholmix2, romix2}, pmon, pmon);
    if (ypres > 1.) {
        tit2 = 1;
        pmon = state.pGSup;
        ypres = 1. / ypres;
        if (state.arq.chkv == 0)
            sinal2 = -1.;
        else
            sinal2 = 0.;
    }

    double masChk2 = state.chokeSup.vazmassSachd(ypres, pmon, tESup, alfSup, betSup, tit2, state.celula[state.ncel - 1].flui,
                                           state.celula[state.ncel - 1].fluicol);
    double maxSup2 = state.chokeSup.vazmaxSachd(pmon, tESup, alfSup, betSup, tit2, state.celula[state.ncel - 1].flui,
                                          state.celula[state.ncel - 1].fluicol);

    if (tit <= 0.01 || fabs(ypres) > fabs(state.chokeSup.razpres)) {
        maxSup2 = masChk2;
    }
    if (surfaceChokeIsShut(state))
        maxSup2 = 0.;

    double masliq;
    double masgas;
    int abertoini = state.aberto;
    double delp;
    if (surfaceChokeIsOpen(state))
        delp = (0.5 / units::kPascalPerKgfPerCm2) * (1 / romix) * (1 / (state.chokeSup.AreaGarg * state.chokeSup.AreaGarg * state.chokeSup.cdchk * state.chokeSup.cdchk)) * masentrada * masentrada;
    else
        delp = 0;

    int masChkSup0 = state.masChkSup;
    state.chokeModeChanged = 0;

    if (currentOutletUsesPressureDrop(state, tit, delp, masentrada, maxSup)) {
        state.aberto = 1;
        double sens = 1.;
        if (masentrada < 0. && state.celula[state.ncel - 1].MliqiniR <= 0)
            sens = 0.;
        state.presfim = state.pGSup + sens * delp;
        state.masChkSup = 0;
        if (state.masChkSup != masChkSup0)
            state.chokeModeChanged = 1;

    } else {
        if (currentOutletCanRemainOpen(state, delp)) {
            state.aberto = 1;
            if (abertoini != state.aberto)
                state.tempoaberto = 1;
        } else {
            state.aberto = 0;
            if (state.tempoaberto > 60)
                state.tempoaberto = 0;
        }
        if ((((tit > -0.01 && state.celula[state.ncel].alf > -0.01) || surfaceChokeIsShut(state)) && state.chokeSup.AreaGarg < 0.6 * state.celula[state.ncel - 1].duto.area && (state.aberto == 0 && (state.tempoaberto == 0 || state.tempoaberto > 60)))) {

            state.aberto = 0;
            state.tempoaberto = 0;
            masliq = sinal * maxSup * (1. - tit);
            masgas = sinal * maxSup * tit;

            // Derivatives of the choke phase flows with pressure, by a finite difference
            // between the current pressure and pmon.
            state.celula[state.ncel].DmasschokeG = -1. * (tit2 * sinal2 * maxSup2 - tit * sinal * maxSup) / (state.presfim * 0.0001);
            state.celula[state.ncel].DmasschokeL = -1. * ((1. - tit2) * ((1 - betSup) * rholp2 / rholmix2) * sinal2 * maxSup2 -
                                                          (1. - tit) * ((1 - betSup) * rholp2 / rholmix) * sinal * maxSup) /
                                                   (state.presfim * 0.0001);
            state.celula[state.ncel].DmasschokeC = -1. * ((1. - tit2) * (betSup * rholc2 / rholmix2) * sinal2 * maxSup2 -
                                                          (1. - tit) * (betSup * rholc / rholmix) * sinal * maxSup) /
                                                   (state.presfim * 0.0001);

            state.masChkSup = 1;
            if (state.masChkSup != masChkSup0)
                state.chokeModeChanged = 1;
            state.celula[state.ncel].fontemassLR = -masliq * (1 - betSup) * rholp / rholmix;
            state.celula[state.ncel].fontemassCR = -masliq * betSup * rholc / rholmix;
            state.celula[state.ncel].fontemassGR = -masgas;

        } else {
            if (state.tempoaberto != 0)
                state.tempoaberto++;
            state.presfim = state.pGSup;
            state.aberto = 1;
            state.masChkSup = 0;
            if (state.masChkSup != masChkSup0)
                state.chokeModeChanged = 1;
        }
    }

    if (state.masChkSup == 0 && (*state.vg1dSP).chaverede == 1) {
        double betloc;
        if ((state.celula[state.ncel - 1].MR - state.celula[state.ncel - 1].MliqiniR) * 0 + 1 * state.celula[state.ncel - 1].MliqiniR > 0.)
            betloc = state.celula[state.ncel - 1].bet;
        else
            betloc = betRev;

        if (state.arq.chkv == 0 || state.celula[state.ncel - 1].MR > 0.)
            sinal = 1.;
        else
            sinal = 0.;

        state.celula[state.ncel].fontemassCR = -sinal * state.celula[state.ncel - 1].QLR * (betloc)*state.celula[state.ncel - 1].rcC;
        state.celula[state.ncel].fontemassLR = -sinal * (state.celula[state.ncel - 1].MliqiniR + state.celula[state.ncel].fontemassCR);
        state.celula[state.ncel].fontemassGR = -sinal * (state.celula[state.ncel - 1].MR - state.celula[state.ncel - 1].MliqiniR);
    }
    state.titVerifica = tit;
}

void applyOutletBufferCondition(const TransientStepState &state, double titRev, double alfRev, double betRev) {

    double tESup = state.celula[state.ncel].temp;
    double alfSup = state.celula[state.ncel].alf;
    double betSup = state.celula[state.ncel].bet;

    double masentrada = state.celula[state.ncel - 1].MRBuf;

    double rholp = state.celula[state.ncel].flui.MasEspLiq(state.celula[state.ncel].presBuf, state.celula[state.ncel].temp);
    double rholc = state.celula[state.ncel].fluicol.MasEspFlu(state.celula[state.ncel].presBuf, state.celula[state.ncel].temp);
    double rholmix = (1 - betSup) * rholp + betSup * rholc;
    double romix = alfSup * state.celula[state.ncel].flui.MasEspGas(state.celula[state.ncel].presBuf, state.celula[state.ncel].temp) + (1 - alfSup) * rholmix;

    double tit = inSituGasMassFraction(state.celula[state.ncel], alfSup, state.celula[state.ncel].presBuf, romix);
    if (tit > 1)
        tit = 1;
    if (state.celula[state.ncel].presBuf < state.pGSup) {
        if ((*state.vg1dSP).chaverede == 0 || state.noextremo == 1)
            tit = 1.;
        else {
            tit = titRev;
            alfSup = alfRev;
            betSup = betRev;
        }
    }

    if (tit == 0 && alfSup > 0.05)
        tit = inSituGasMassFraction(state.celula[state.ncel], alfSup, state.celula[state.ncel].presBuf, romix);

    romix = tit * (1. / state.celula[state.ncel].rgC) + (1 - tit) * (1. / rholmix);
    romix = 1 / romix;

    double masChk;

    double sinal = 1.;
    double pmon = state.celula[state.ncel].presBuf;

    double ypres = state.pGSup / state.celula[state.ncel].presBuf;
    if (ypres > 1.) {
        if (state.arq.chkv == 0)
            sinal = -1.;
        else
            sinal = 0.;
        if ((*state.vg1dSP).chaverede == 0 || state.noextremo == 1)
            tit = 1.;
        else {
            tit = titRev;
            alfSup = alfRev;
            betSup = betRev;
        }
        pmon = state.pGSup;
        ypres = 1. / ypres;
    }

    masChk = state.chokeSup.vazmassSachd(ypres, pmon, tESup, alfSup, betSup, tit, state.celula[state.ncel - 1].flui,
                                   state.celula[state.ncel - 1].fluicol);
    double maxSup = state.chokeSup.vazmaxSachd(pmon, tESup, alfSup, betSup, tit, state.celula[state.ncel - 1].flui,
                                  state.celula[state.ncel - 1].fluicol);

    if (tit <= 0.01 || fabs(ypres) > fabs(state.chokeSup.razpres)) {
        maxSup = masChk;
    }
    if (surfaceChokeIsShut(state))
        maxSup = 0.;

    double masliq;
    double masgas;

    double delp;
    if (surfaceChokeIsOpen(state))
        delp = (0.5 / units::kPascalPerKgfPerCm2) * (1 / romix) *
               (1 / (state.chokeSup.AreaGarg * state.chokeSup.AreaGarg * state.chokeSup.cdchk * state.chokeSup.cdchk)) * masentrada * masentrada;
    else
        delp = 0.;

    if (bufferedOutletUsesPressureDrop(state, tit, delp, masentrada, maxSup)) {
        state.aberto = 1;
        updateBufferedNetworkSources(state, betRev);
    } else {
        if (((tit > -0.01 && state.celula[state.ncel].alf > -0.01) || surfaceChokeIsShut(state)) &&
            state.chokeSup.AreaGarg < 0.6 * state.celula[state.ncel - 1].duto.area && (state.aberto == 0 && (state.tempoaberto == 0 || state.tempoaberto > 60))) {

            masliq = sinal * maxSup * (1. - tit);
            masgas = sinal * maxSup * tit;
            state.fontemassPRBuf = -masliq * (1 - betSup) * rholp / rholmix;
            state.fontemassCRBuf = -masliq * betSup * rholc / rholmix;
            state.fontemassGRBuf = -masgas;
        }
        if (state.masChkSup == 1 && (*state.vg1dSP).chaverede == 1) {
            state.celula[state.ncel].fontemassCR = state.fontemassCRBuf;
            state.celula[state.ncel].fontemassLR = state.fontemassPRBuf;
            state.celula[state.ncel].fontemassGR = state.fontemassGRBuf;

            state.celula[state.ncel].DmasschokeG = 0.;
            state.celula[state.ncel].DmasschokeL = 0.;
            state.celula[state.ncel].DmasschokeC = 0.;
        } else if (state.masChkSup == 0 && (*state.vg1dSP).chaverede == 1) {
            updateBufferedNetworkSources(state, betRev);
        }
    }
}

void computeImplicitTimeStep(const TransientStepState &state, int explicitScheme) {
    applyChokeTimeStepControls(state);
    restrictTimeStepByTransport(state);

    if (state.timeStepRestricted == 1 && state.arq.desligaPenalizaDT == 0) {
        if (state.alteraTempo < 2)
            state.dt /= 10.;
        state.alteraTempo++;
        if (state.alteraTempo > 10)
            state.alteraTempo = 0;
    }

    state.dt = state.mult * state.dt;
    if (state.dt > state.arq.dtmax)
        state.dt = state.arq.dtmax;

    applyScheduledTimeStepEvents(state);

    if (explicitScheme != 0)
        computeExplicitTimeStep(state);

    assignCellTimeSteps(state);

    for (int i = 0; i <= state.ncel; i++) {
        if (state.celula[i].acsr.tipo == kAccessoryRadialPorous) {
            state.celula[i].acsr.radialPoro.dt = state.dt;
        } else if (state.celula[i].acsr.tipo == kAccessoryPorous2D) {
            state.celula[i].acsr.poroso2D.dt = state.dt;
        }
    }
}

void computeExplicitTimeStep(const TransientStepState &state) {

    for (int i = 0; i <= state.ncel; i++) {
        state.celula[i].relacoesSonicas();
        double maximumPropagationSpeed = fabs(state.celula[i].autval1);
        if (fabs(state.celula[i].autval1) < fabs(state.celula[i].autval2))
            maximumPropagationSpeed = fabs(state.celula[i].autval2);
        double dtaux = 0.8 * state.celula[i].dx / maximumPropagationSpeed;
        if (dtaux < state.dt)
            state.dt = dtaux;
    }
}

void computeTimeStep(const TransientStepState &state, int vexpli) {

    if ((*state.vg1dSP).lixo5 < (*state.vg1dSP).localtiny && (*state.vg1dSP).chaverede == 0) {
        state.arq.imprimeProfile(state.celula, state.flut, (*state.vg1dSP).lixo5, state.indTramo);
        if (state.arq.lingas > 0 && state.arq.nvalvgas > 0)
            state.arq.imprimeProfileG(state.celulaG, state.flutG, (*state.vg1dSP).lixo5, state.indTramo);
        state.arq.imprimeProfileTrans(state.celula, state.ncelperftransp.data(), (*state.vg1dSP).lixo5, state.indTramo);
    }
    state.dt = state.arq.dtmax;

    penalizeOscillatingFractions(state);

    for (int i = 0; i <= state.ncel; i++) {
        if (state.celula[i].acsr.tipo == kAccessoryRadialPorous) {
            state.celula[i].acsr.radialPoro.defineDT(0);
            if (state.celula[i].acsr.radialPoro.dt < state.dt)
                state.dt = state.celula[i].acsr.radialPoro.dt;
        }
        if (state.celula[i].acsr.tipo == kAccessoryPorous2D) {
            state.celula[i].acsr.poroso2D.defineDT(0);
            if (state.celula[i].acsr.poroso2D.dt < state.dt)
                state.dt = state.celula[i].acsr.poroso2D.dt;
        }
    }

    computeImplicitTimeStep(state, vexpli);
}

void captureValveAreaRatios(const TransientStepState &state, double *destination) {
    int celpos = state.arq.master1.posic;
    destination[0] = state.celula[celpos].acsr.chk.AreaGarg / state.celula[celpos].duto.area;
    for (int i = 1; i <= state.arq.nvalv; i++) {
        celpos = state.arq.valv[i - 1].posicP;
        destination[i] = state.celula[celpos].acsr.chk.AreaGarg / state.celula[celpos].duto.area;
    }
}

void dampMaximumTimeStep(const TransientStepState &state) {

    state.dtCFL.push_back(state.dtauxCFL);
    state.dtSim.push_back(state.dtauxFinal);
    state.dtCFLTotal += state.dtauxCFL;
    state.dtSimTotal += state.dtauxFinal;
    state.kontarestriDt++;
    if (state.kSP > 10) {
        state.dtCFLTotal -= state.dtCFL.front();
        state.dtCFL.erase(state.dtCFL.begin());
        state.dtSimTotal -= state.dtSim.front();
        state.dtSim.erase(state.dtSim.begin());
        if (state.kontarestriDt > 10 && state.timeStepRestricted == 1) {
            state.timeStepRestricted = 0;
            state.kontarestriDt = 0;
        }
    }
    state.dtCFLMed = state.dtCFLTotal / 10;
    state.dtSimMed = state.dtSimTotal / 10.;
    if ((state.dtSimMed < state.dtCFLMed / 2 && state.kontarestriDt > 10)) {
        state.timeStepRestricted = 1;
        state.kontarestriDt = 0;
    }
}

void evaluatePressureRateOfChange(const TransientStepState &state, int vexpli) {
    double dpdtRef = 2 * state.arq.taxaDespre;
    double dpdtMax = 0.;
    double dTdtMax = 0.;
    if (state.modeloCompleto == 1) {
        state.modeloCompleto = 0;
        int firstCell = 0;
        while (firstCell < state.ncel) {
            double modDpDt = 0.;
            double modDTDt = 0.;
            int nBloco = 10;
            if (state.ncel - firstCell < nBloco)
                nBloco = state.ncel - firstCell;
            for (int j = 0; j < nBloco; j++) {
                modDpDt += fabs(state.celula[firstCell + j].pres - state.celula[firstCell + j].presini) / (state.dt);
                modDTDt += fabs(state.celula[firstCell + j].temp - state.celula[firstCell + j].tempini) / (state.dt);
            }
            firstCell += nBloco;
            modDpDt /= nBloco;
            modDTDt /= nBloco;
            if (modDpDt > dpdtMax)
                dpdtMax = modDpDt;
            if (modDTDt > dTdtMax)
                dTdtMax = modDTDt;
            if (modDpDt > dpdtRef)
                state.modeloCompleto = 1;
        }
        state.taxaDpMax.push_back(dpdtMax);
        state.taxaDTMax.push_back(dTdtMax);
        if (state.taxaDpMax.size() > 10)
            state.taxaDpMax.erase(state.taxaDpMax.begin());
        if (state.taxaDTMax.size() > 10)
            state.taxaDTMax.erase(state.taxaDTMax.begin());
        int nvec = state.taxaDpMax.size();
        int nvecT = state.taxaDTMax.size();
        state.DpMaxMed = 0.;
        state.DTMaxMed = 0.;
        for (int i = 0; i < nvec; i++)
            state.DpMaxMed += state.taxaDpMax[i];
        for (int i = 0; i < nvecT; i++)
            state.DTMaxMed += state.taxaDTMax[i];
        state.DpMaxMed /= nvec;
        state.DTMaxMed /= nvecT;
        if (state.DpMaxMed > dpdtRef)
            state.modeloCompleto = 1;
        if (state.chokeSup.AreaGarg / state.celula[state.ncel - 1].duto.area < 1e-3 &&
            (state.DpMaxMed > state.arq.taxaDespre / 10. || state.DTMaxMed > 0.001))
            state.modeloCompleto = 1;
        int linAberta = 1;
        for (int i = 0; i <= state.arq.nvalv; i++)
            if (state.valveAreaRatiosAfterUpdate[i] <= 1e-3)
                linAberta = 0;
        if ((linAberta == 1 && state.chokeSup.AreaGarg / state.celula[state.ncel - 1].duto.area > 1e-3))
            state.modeloCompleto = 1;
    }
    for (int i = 0; i <= state.arq.nvalv; i++)
        if (state.valveAreaRatiosAfterUpdate[i] != state.valveAreaRatiosBeforeUpdate[i])
            state.modeloCompleto = 0;
    if ((state.DpMaxMed > 10 || state.DTMaxMed > 1) && state.modeloCompleto == 1 && vexpli == 0) {
        state.modeloCompleto = 0;
    }
}

void restrictTimeStepByValve(const TransientStepState &state) {

    if (state.arq.ConContEntrada == 0 && (*state.vg1dSP).chaveRedeParalela == 0) {
        double dtaux = state.celula[0].dt;
        if (state.reinicia == -1) {
            for (int i = 1; i <= state.ncel; i++)
                if (dtaux > state.celula[i].dt)
                    dtaux = state.celula[i].dt;
        }
        double minimumTimeStep = valveRestrictedTimeStep(state, 0, dtaux);
        for (int i = 1; i <= state.arq.nvalv; i++) {
            double candidate = valveRestrictedTimeStep(state, i, dtaux);
            if (candidate < minimumTimeStep)
                minimumTimeStep = candidate;
        }
        state.celula[0].dt = minimumTimeStep;
    }
}

void restartFractionEvolutionInitial(const TransientStepState &state) {
    for (int i = 0; i <= state.ncel; i++) {
        const Cel &cell = state.celula[i];
        if (cell.dt < state.dt)
            state.dt = cell.dt;
        if (cell.dt1 < state.dt)
            state.dt = cell.dt1;
        if (cell.dt2 < state.dt)
            state.dt = cell.dt2;
        if (cell.dtPig < state.dt)
            state.dt = cell.dtPig;
    }
}

void restartFractionEvolutionSub(const TransientStepState &state) {
    for (int i = 0; i <= state.ncel; i++) {
        if (state.celula[i].pres > -10.) {
            state.celula[i].alf = state.celula[i].alfini;
            state.celula[i].alfPigE = state.celula[i].alfPigEini;
            state.celula[i].alfPigD = state.celula[i].alfPigDini;
        }
    }
}

void restartFractionEvolution(const TransientStepState &state, const gaslift::GasLiftState &gasLiftDependencies, const thermal::ThermalState &thermalDependencies) {
    assignCellTimeSteps(state);
    if (state.arq.lingas > 0) {
        for (int i = 0; i <= state.ncelGas; i++)
            state.celulaG[i].FeiticoDoTempo();
        if (state.arq.descarga == 1) {
            state.celInter = state.celInterIni;
            state.dtInter = state.dtInterIni;
            state.velInter = state.velInterIni;
        }
        gaslift::advanceGasSubStep(gasLiftDependencies, thermalDependencies);
    }
    restartFractionEvolutionSub(state);
    for (int i = 0; i <= state.ncel; i++) {
        state.celula[i].bet = state.celula[i].betini;
        state.celula[i].razPig = state.celula[i].razPigini;
        state.celula[i].betPigE = state.celula[i].betPigEini;
        state.celula[i].betPigD = state.celula[i].betPigDini;
    }
}

void evolveFractions(const TransientStepState &state, double alfrev, [[maybe_unused]] double betrev, [[maybe_unused]] int ciclo) {

    CapturaExcecao capturaOmp;
#pragma omp parallel for num_threads((*state.vg1dSP).ntrd)
    for (int i = 0; i < state.ncel; i++) {
        try {
            state.celula[i].avancalf(state.reinicia, state.ncel);
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();
    if (state.ncel >= 0) {
        updateOutletVoidFraction(state, state.ncel, alfrev);
        if (state.celula[state.ncel].alf < 0.01 && state.aberto == 0)
            state.celula[state.ncel].alf = 0.01;
    }
#pragma omp parallel for num_threads((*state.vg1dSP).ntrd)
    for (int i = 0; i < state.ncel; i++) {
        try {
            state.celula[i].avancbet(state.reinicia, state.ncel);
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();
    if (state.ncel >= 0) {
        updateOutletComplementaryFraction(state, state.ncel);
    }
#pragma omp parallel for num_threads((*state.vg1dSP).ntrd)
    for (int i = 0; i <= state.ncel; i++) {
        try {
            if (i < state.ncel && state.celula[i].estadoPig == 1) {
                state.celula[i].avancPig(state.reinicia);
                state.celula[i].avancalfPig();
                state.celula[i].avancbetPig();
            } else {
                state.celula[i].alfPigE = state.celula[i].alf;
                state.celula[i].betPigE = state.celula[i].bet;
                state.celula[i].alfPigD = state.celula[i].alf;
                state.celula[i].betPigD = state.celula[i].bet;
            }
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();
    for (int i = 0; i <= state.ncel; i++) {
        if (state.celula[i].correrGlobHol == 1) {
            if (state.celula[i].reiniciaAlf < 0 || state.celula[i].reiniciaBet < 0 || state.celula[i].reiniciaPig < 0)
                state.reinicia = -1;
            state.celula[i].reiniciaAlf = 0;
            state.celula[i].reiniciaBet = 0;
            state.celula[i].reiniciaPig = 0;
        }
    }
}

void updatePig(const TransientStepState &state) {
    for (int i = 1; i <= state.ncel; i++) {
        state.celula[i].velPigini = state.celula[i].velPig;
        state.celula[i].estadoPigini = state.celula[i].estadoPig;
        state.celula[i].indpigini = state.celula[i].indpig;
    }
    for (int i = 1; i <= state.ncel; i++) {
        if (i < state.ncel && state.celula[i].estadoPig == 1) {
            if (state.celula[i].velPig >= 0) {
                if (state.celula[i].razPig >= 1. - (*state.vg1dSP).localtiny) {
                    state.celula[i].estadoPig = 0;
                    state.celula[i + 1].estadoPig = 1;

                    state.celula[i].razPig = 0.;
                    state.celula[i + 1].razPig = 0.;
                    state.celula[i + 1].indpig = state.celula[i].indpig;
                    state.celula[i].indpig = -1;
                    state.celula[i + 1].velPig = state.celula[i].velPig;
                    state.celula[i + 1].alfPigE = state.celula[i].alf;
                    state.celula[i + 1].betPigE = state.celula[i].bet;
                }
            } else {
                if (state.celula[i].razPig <= (*state.vg1dSP).localtiny) {
                    state.celula[i].estadoPig = 0;
                    state.celula[i - 1].estadoPig = 1;
                    state.celula[i].razPig = 0.;
                    state.celula[i - 1].razPig = 1.;
                    state.celula[i - 1].indpig = state.celula[i].indpig;
                    state.celula[i].indpig = -1;
                    state.celula[i - 1].velPig = state.celula[i].velPig;
                    state.celula[i - 1].alfPigD = state.celula[i].alf;
                    state.celula[i - 1].betPigD = state.celula[i].bet;
                }
            }
        }
    }
    preparePigFaceFractions(state);

}

void solvePressureVolumeCoupling(const TransientStepState &state, int vexpli, int ciclo) {
    CapturaExcecao capturaOmp;
#pragma omp parallel for default(none) shared(state, capturaOmp) firstprivate(ciclo, vexpli) schedule(static) num_threads((*state.vg1dSP).ntrd)
    for (int i = 0; i <= state.ncel; i++) {
        try {
            state.celula[i].GeraLocal(state.presfim, state.masChkSup, state.ncel, state.arq.master1.razareaativ, state.presE, state.tempE, state.titE, state.betaE, ciclo,
                                state.modeloCompleto, state.noextremo, state.arq.corrigeContSep, state.chokeSup.AreaGarg, vexpli);
            for (int j = 0; j < 6; j++) {
                state.productionMatrix[2 * i][j - 3] = state.celula[i].local[0][j];
                state.productionMatrix[2 * i + 1][j - 3] = state.celula[i].local[1][j];
            }
            state.productionSolution[2 * i] = state.celula[i].TL[0];
            state.productionSolution[2 * i + 1] = state.celula[i].TL[1];
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();

    state.productionMatrix.GaussElimPP(state.productionSolution);
}

void refreshFluidMiniTable(const TransientStepState &state) {
    generateFluidMiniTables(state);
    for (int i = 0; i < state.ncel; i++) {

        double pres = state.celula[i].pres;
        double temp = state.celula[i].temp;

        double betIV = state.celula[i].bet;
        double rsV = state.celula[i].flui.RS(state.celula[i].pres, state.celula[i].temp);
        double boV = state.celula[i].flui.BOFunc(state.celula[i].pres, state.celula[i].temp, rsV);
        double baV = state.celula[i].flui.BAFunc(state.celula[i].pres, state.celula[i].temp);
        double bswV = state.celula[i].flui.BSW * baV / (boV + baV * state.celula[i].flui.BSW - state.celula[i].flui.BSW * boV);
        double rhoOVol = state.celula[i].flui.MasEspoleo(state.celula[i].pres, state.celula[i].temp);
        double rhoWVol = state.celula[i].flui.MasEspAgua(state.celula[i].pres, state.celula[i].temp);
        double titVol = (1 - bswV) * rhoOVol / ((1 - bswV) * rhoOVol + bswV * rhoWVol);

        (void)state.celula[i].flui.MasEspGas(state.celula[i].pres, state.celula[i].temp);
        (void)state.celula[i].flui.Zdran(state.celula[i].pres, state.celula[i].temp);
        (void)state.celula[i].flui.FracMassHidra(state.celula[i].pres, state.celula[i].temp);
        (void)state.celula[i].flui.PB(state.celula[i].pres, state.celula[i].temp);
        state.celula[i].nMol = (state.celula[i].flui.MasEspLiq(pres, temp) * (1. - state.celula[i].alf) * (1. - betIV) * titVol +
                          state.celula[i].rgC * state.celula[i].alf) *
                         state.celula[i].duto.area * state.celula[i].dx / state.celula[i].flui.Pmol;
        state.celula[i].nMolIni = state.celula[i].nMol;
    }
}

void refreshInletCondition(const TransientStepState &state) {
    if (state.arq.ConContEntrada != 1)
        return;

    if (state.arq.tipoFluido == 0 && state.arq.flashCompleto == 2) {
        refreshCompositionalInletQuality(state);
    } else if (state.arq.tipoFluido == 1) {
        refreshGasInletFractions(state);
    }
}

void solveTransientStep(const TransientSolveState &state, const TransientDependencies &dependencies,
                        double titRev, double alfRev, double reverseLiquidFraction,
                        int nrede, const ProFlu *reverseFluid) {
    const auto begin = chrono::steady_clock::now();
    double velmaxdesc = 0.;
    if ((*state.step.vg1dSP).chaverede == 0)
        velmaxdesc = advanceStandaloneTransientStep(
            state, dependencies, titRev, alfRev, reverseLiquidFraction);

    finalizeTransientCellState(state, dependencies, reverseFluid);
    updateTransientMovingMeans(state);
    finalizeBuriedPipeConduction(state.step);
    thermal::finalizeAxisymmetricThermalField(dependencies.thermal, state.step.indTramo);

    constexpr int MaxKontaImpres = 1000;
    int ordemImpT = 0;
    if ((fabs(state.step.arq.logevento[state.contaLog].instante - (*state.step.vg1dSP).lixo5) < state.step.dt) ||
        progressReportIsDue(state, MaxKontaImpres) ||
        (*state.step.vg1dSP).lixo5 < 1e-15) {
        state.printPassCount++;
        ordemImpT = 1;
    }

    if ((*state.step.vg1dSP).chaverede != 0)
        (*state.step.vg1dSP).lixo5 = (*state.step.vg1dSP).lixo5R;
    writeProfiles(state, nrede);
    writeTrends(state, dependencies, ordemImpT, velmaxdesc, nrede);
    const auto end = chrono::steady_clock::now();
    (*state.step.vg1dSP).contador = state.step.kSP;
    writeScreenOutput(state, begin, end);

    const int maxEvento = state.step.arq.logevento.size();
    writeEventLog(state, maxEvento);
    writeProgressReport(state, MaxKontaImpres);

    state.step.kSP++;
    state.KontaImprime++;
    if ((*state.step.vg1dSP).chaverede == 0)
        (*state.step.vg1dSP).lixo5 += state.step.dt;
}

void fillFluidMiniTable(const TransientStepState &state, ProFlu &flui) {
    ProFlu fluC;
    fluC = flui;
    fluC.atualizaPropCompStandard();
    fillMiniTableCornersAtMinPressure(state, fluC, flui);
    fillMiniTableCornersAtMaxPressure(state, fluC, flui);

    std::pair<double, int> titVec[4];

    for(int j=0;j<2;j++){
        for(int k=0;k<2;k++){
            titVec[2*j+k]={flui.miniTabDin.tit[j][k],2*j+k};
        }
    }
    std::sort(titVec, titVec + 4);
    supplyAbsentGasProperties(flui, titVec);
    supplyAbsentLiquidProperties(flui, titVec);
}

void generateFluidMiniTables(const TransientStepState &state) {
    (*state.vg1dSP).modoTransiente = 0;
    CapturaExcecao capturaOmp;
#pragma omp parallel for num_threads((*state.vg1dSP).ntrd)
    for (int i = 0; i <= state.ncel; i++) {
        try {
            double delp;
            double delt;
            delp = 0.5 * state.celula[i].pres;
            if (delp > state.arq.miniTabDp)
                delp = state.arq.miniTabDp;
            if (delp < 5) {
                state.celula[i].flui.miniTabDin.pmax = state.celula[i].pres + 5.;
                state.celula[i].flui.miniTabDin.pmin = state.celula[i].pres - delp;
                if (state.celula[i].flui.miniTabDin.pmin < 0.9)
                    state.celula[i].flui.miniTabDin.pmin = 0.9;
            } else {
                state.celula[i].flui.miniTabDin.pmax = state.celula[i].pres + delp;
                state.celula[i].flui.miniTabDin.pmin = state.celula[i].pres - delp;
            }
            delt = state.arq.miniTabDt;
            state.celula[i].flui.miniTabDin.tmax = state.celula[i].temp + delt;
            state.celula[i].flui.miniTabDin.tmin = state.celula[i].temp - delt;
            if(state.arq.miniTabAtraso > 0)fillFluidMiniTable(state, state.celula[i].flui);
            if (state.celula[i].acsr.tipo == kAccessoryGasInjection) {
                refreshAccessoryFluidMiniTable(state, i, state.celula[i].acsr.injg.FluidoPro);
            } else if (state.celula[i].acsr.tipo == kAccessoryLiquidInjection) {
                refreshAccessoryFluidMiniTable(state, i, state.celula[i].acsr.injl.FluidoPro);
            } else if (state.celula[i].acsr.tipo == kAccessoryInflowPerformance) {
                refreshAccessoryFluidMiniTable(state, i, state.celula[i].acsr.ipr.FluidoPro);
            } else if (state.celula[i].acsr.tipo == kAccessoryRadialPorous) {
                if(state.arq.miniTabAtraso > 0)state.celula[i].acsr.radialPoro.geraMiniTabFlu();
            } else if (state.celula[i].acsr.tipo == kAccessoryPorous2D) {
                if(state.arq.miniTabAtraso > 0)state.celula[i].acsr.poroso2D.geraMiniTabFlu();
            } else if (state.celula[i].acsr.tipo == kAccessoryLeak) {
                refreshAccessoryFluidMiniTable(state, i, state.celula[i].acsr.fontechk.fluidoP);
            } else if (state.celula[i].acsr.tipo == kAccessoryMultipleSource) {
                refreshAccessoryFluidMiniTable(state, i, state.celula[i].acsr.injm.FluidoPro);
            }
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();
    (*state.vg1dSP).modoTransiente = 1;
}

void storePreviousSources(const TransientStepState &state) {
    for (int i = 0; i <= state.ncel; i++) {
        state.celula[i].fontemassLRini = state.celula[i].fontemassLR;
        state.celula[i].fontemassCRini = state.celula[i].fontemassCR;
        state.celula[i].fontemassGRini = state.celula[i].fontemassGR;
    }
}

void evaluateWaxDeposition(const TransientStepState &state) {
    for (int i = 0; i <= state.ncel; i++) {
        if (i < state.ncel)
            state.celula[i].WaxDeposition(state.arq.detalParafina, state.ncel);
        else {
            if (state.masChkSup == 0 || state.celula[state.ncel].Mliqini > 0) {
                double cpDep = state.celula[i - 1].duto.cp[0];
                double kDep = state.celula[i - 1].duto.cond[0];
                double rhoDep = state.celula[i - 1].duto.rhoC[0];
                state.celula[i].deltaPar = state.celula[i - 1].deltaPar;
                if (state.celula[i].parafinado == 0 && state.celula[i].deltaPar > 0.) {
                    state.celula[i].duto.atualizaCamada(state.celula[i].deltaPar, state.arq.detalParafina.rug, cpDep, kDep, rhoDep);
                    state.celula[i].calor.atualiza(state.celula[i].duto, 1);
                    state.celula[i].parafinado = 1;
                } else if (state.celula[i].deltaPar > 0.) {
                    state.celula[i].duto.atualizaCamada2(state.celula[i].deltaPar, cpDep, kDep, rhoDep);
                    state.celula[i].calor.atualiza2(state.celula[i].duto);
                }
            } else
                state.celula[i].WaxDeposition(state.arq.detalParafina, state.ncel);
        }
    }
}

void storePreviousFractionsAndMovePigs(const TransientStepState &state) {

    state.celula[0].alfini = state.celula[0].alf;
    state.celula[0].betini = state.celula[0].bet;

    if (state.arq.ConContEntrada == 0) {
        state.celula[0].alfLini = state.celula[0].alfini;
        state.celula[0].betLini = state.celula[0].betini;
    } else {
        state.celula[0].alfLini = state.titE;
        state.celula[0].betLini = state.betaE;
    }

    state.indpigPini = state.indpigP;
    state.indpigP = 0;

    for (int i = 0; i <= state.ncel; i++) {
        state.celula[i].estadoPigini = state.celula[i].estadoPig;
        state.celula[i].dalfdt = (state.celula[i].alf - state.celula[i].alfini) / state.celula[i].dt;
        state.celula[i].alfini = state.celula[i].alf;
        if (i > 0)
            state.celula[i - 1].alfRini = state.celula[i].alfini;
        if (i < state.ncel)
            state.celula[i + 1].alfLini = state.celula[i].alfini;
        state.celula[i].betini = state.celula[i].bet;
        if (i > 0)
            state.celula[i - 1].betRini = state.celula[i].betini;
        if (i < state.ncel)
            state.celula[i + 1].betLini = state.celula[i].betini;

        state.celula[i].alfPigDini = state.celula[i].alfPigD;
        state.celula[i].betPigDini = state.celula[i].betPigD;
        state.celula[i].alfPigEini = state.celula[i].alfPigE;
        state.celula[i].betPigEini = state.celula[i].betPigE;

        state.celula[i].alfPigERini = state.celula[i].alfPigER;
        state.celula[i].betIini = state.celula[i].betI;
        state.celula[i].betRIini = state.celula[i].betRI;
        state.celula[i].betLIini = state.celula[i].betLI;

        if (i > 0)
            state.celula[i - 1].alfPigER = state.celula[i].alfPigE;
        if (i == state.ncel)
            state.celula[i].alfPigER = state.celula[i].alf;
        state.celula[i].DelPig = 0.;
        state.celula[i].RazAreaPig = 0.;
        state.celula[i].cdpig = 1.;
        if (state.celula[i].estadoPig == 1) {
            updateActivePigState(state, i);
        }
        state.celula[i].razPigini = state.celula[i].razPig;
    }
    state.celula[state.ncel].alfRini = state.celula[state.ncel].alfini;
    state.celula[state.ncel].betRini = state.celula[state.ncel].betini;
}

void cacheCellAndFaceDensities(const TransientStepState &state) {

    state.celula[0].rpC = state.celula[0].flui.MasEspLiq(state.celula[0].pres, state.celula[0].temp);
    state.celula[0].rgC = state.celula[0].flui.MasEspGas(state.celula[0].pres, state.celula[0].temp);
    state.celula[0].rcC = state.celula[0].fluicol.MasEspFlu(state.celula[0].pres, state.celula[0].temp);
    state.celula[0].rpL = state.celula[0].rpC;
    state.celula[0].rgL = state.celula[0].rgC;
    state.celula[0].rcL = state.celula[0].rcC;

    state.celula[0].rpCi = state.celula[0].rpC;
    state.celula[0].rgCi = state.celula[0].rgC;
    state.celula[0].rcCi = state.celula[0].rcC;
    state.celula[0].rpLi = state.celula[0].rpCi;
    state.celula[0].rgLi = state.celula[0].rgCi;
    state.celula[0].rcLi = state.celula[0].rcCi;

    state.celula[0].mipC = state.celula[0].flui.ViscOleo(state.celula[0].pres, state.celula[0].temp);
    state.celula[0].migC = state.celula[0].flui.ViscGas(state.celula[0].pres, state.celula[0].temp);
    state.celula[0].micC = state.celula[0].fluicol.VisFlu(state.celula[0].pres, state.celula[0].temp);

    CapturaExcecao capturaOmp;
#pragma omp parallel for num_threads((*state.vg1dSP).ntrd)
    for (int i = 1; i <= state.ncel; i++) {
        try {
            double p;
            double t;
            p = state.celula[i].pres;
            t = state.celula[i].temp;
            state.celula[i].rpC = state.celula[i].flui.MasEspLiq(p, t);
            state.celula[i].rgC = state.celula[i].flui.MasEspGas(p, t);
            state.celula[i].rcC = state.celula[i].fluicol.MasEspFlu(p, t);

            state.celula[i].mipC = state.celula[i].flui.ViscOleo(p, t);
            state.celula[i].migC = state.celula[i].flui.ViscGas(p, t);
            state.celula[i].micC = state.celula[i].fluicol.VisFlu(p, t);

            double tmed = state.celula[i - 1].temp;
            if (state.celula[i].VTemper < 0.)
                tmed = state.celula[i].temp;
            ProFlu flu;
            if (state.celula[i].QL < 0.)
                flu = state.celula[i].flui;
            else
                flu = state.celula[i - 1].flui;
            state.celula[i].rpCi = flu.MasEspLiq(state.celula[i].presaux, tmed);
            state.celula[i].rgCi = flu.MasEspGas(state.celula[i].presaux, tmed);
            state.celula[i].rcCi = state.celula[i].fluicol.MasEspFlu(state.celula[i].presaux, tmed);
        } catch (...) {
            capturaOmp.guarda();
        }
    }
    capturaOmp.relanca();
    for (int i = 1; i <= state.ncel; i++) {

        state.celula[i - 1].rpR = state.celula[i].rpC;
        state.celula[i - 1].rgR = state.celula[i].rgC;
        state.celula[i - 1].rcR = state.celula[i].rcC;
        state.celula[i].rpL = state.celula[i - 1].rpC;
        state.celula[i].rgL = state.celula[i - 1].rgC;
        state.celula[i].rcL = state.celula[i - 1].rcC;

        state.celula[i - 1].mipR = state.celula[i].mipC;
        state.celula[i - 1].migR = state.celula[i].migC;
        state.celula[i - 1].micR = state.celula[i].micC;

        state.celula[i - 1].rpRi = state.celula[i].rpCi;
        state.celula[i - 1].rgRi = state.celula[i].rgCi;
        state.celula[i - 1].rcRi = state.celula[i].rcCi;
        state.celula[i].rpLi = state.celula[i - 1].rpCi;
        state.celula[i].rgLi = state.celula[i - 1].rgCi;
        state.celula[i].rcLi = state.celula[i - 1].rcCi;
    }
    state.celula[state.ncel].rpR = state.celula[state.ncel].rpC;
    state.celula[state.ncel].rgR = state.celula[state.ncel].rgC;
    state.celula[state.ncel].rcR = state.celula[state.ncel].rcC;

    state.celula[state.ncel].mipR = state.celula[state.ncel].mipC;
    state.celula[state.ncel].migR = state.celula[state.ncel].migC;
    state.celula[state.ncel].micR = state.celula[state.ncel].micC;
}

}  // namespace sisprod::transient
