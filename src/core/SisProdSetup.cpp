#include "SisProd.h"
#include "SisProdSetupInternal.h"
#include "SisProdConstants.h"
#include "UnitConversions.h"
#include <concepts>
#include <math.h>
#include <numbers>

using enum sisprod::AccessoryKind;

namespace {

template <typename Apply>
void forEachSourceFluid(Cel &cell, Apply &&apply) {
    auto visit = [&](ProFlu &fluid, const double &pres, const double &temp) {
        if constexpr (std::invocable<Apply &, ProFlu &>)
            apply(fluid);
        else
            apply(fluid, pres, temp);
    };
    acessorio &source = cell.acsr;
    if (source.tipo == kAccessoryLiquidInjection) {
        visit(source.injl.FluidoPro, cell.pres, cell.temp);
    } else if (source.tipo == kAccessoryInflowPerformance) {
        visit(source.ipr.FluidoPro, cell.pres, cell.temp);
    } else if (source.tipo == kAccessoryMultipleSource) {
        visit(source.injm.FluidoPro, cell.pres, cell.temp);
    } else if (source.tipo == kAccessoryRadialPorous) {
        visit(source.radialPoro.flup, cell.pres, cell.temp);
        for (int k = 0; k < source.radialPoro.ncel; k++)
            visit(source.radialPoro.celula[k].flup, source.radialPoro.celula[k].Pcamada, source.radialPoro.tRes);
    } else if (source.tipo == kAccessoryPorous2D) {
        visit(source.poroso2D.dados.flup, cell.pres, cell.temp);
        for (int k = 0; k < source.poroso2D.dados.transfer.ncel; k++)
            visit(source.poroso2D.dados.transfer.celula[k].flup, source.poroso2D.dados.transfer.celula[k].Pcamada,
                  source.poroso2D.dados.transfer.tRes);
        for (int k = 0; k < source.poroso2D.malha.nele; k++)
            visit(source.poroso2D.malha.mlh2d[k].flup, source.poroso2D.malha.mlh2d[k].cel2D.presC,
                  source.poroso2D.malha.mlh2d[k].tRes);
    }
}

template <typename Row, typename Convert>
void readPvtSimRow(ifstream &file, string &word, const char *name, Row &row, int last, Convert convert) {
    while (word != name)
        file >> word;
    char line[4000];
    file.get(line, 4000);
    char *token = strtok(line, " ,()=");
    row[0] = convert(atof(token));
    for (int k = 1; k <= last; k++) {
        token = strtok(NULL, " ,");
        row[k] = convert(atof(token));
    }
}

void writeTable(const string &path, const FullMtx<double> &table) {
    ofstream file(path.c_str(), ios_base::out);
    file << table;
}

double reducedSolutionGasRatio(double pres, double temp, double bubblePressure, const ProFlu &fluid) {
    double TFa = 1.8 * temp + 32;

    constexpr double A0 = 6542.69213 * 1e-11;
    constexpr double A1 = 2.60464618;
    constexpr double A2 = 1.21334544;
    constexpr double A3 = 0.16464125;
    constexpr double A4 = 1.19382967;
    constexpr double B0 = 87 * 1e-8;
    constexpr double B1 = 4.77390016;
    constexpr double B2 = 1.77267703;
    constexpr double B3 = -0.73072038;
    constexpr double B4 = 1.58093857;
    constexpr double C0 = 3226.09 * 1e-6;
    constexpr double C1 = 0.09281075;
    constexpr double C2 = 0.13633665;
    constexpr double C3 = 0.09634381;
    constexpr double C4 = 0.53238728;
    constexpr double D0 = 1.00544053;
    constexpr double D1 = -0.00134177;
    constexpr double D2 = 0.51839397;

    double yco2 = fluid.yco2;
    double Deng = fluid.Deng;
    double API = fluid.API;
    double multCor = (D0 + D1 * yco2 * pow(TFa, D2));
    double pbtemp = bubblePressure;

    double pcor = (pres * 0.9678411) * 14.69595 * multCor;
    double pr = pcor / pbtemp;

    double a1 = A0 * pow(Deng, A1) * pow(API, A2) * pow(TFa, A3) * pow(pbtemp, A4);
    double a2 = B0 * pow(Deng, B1) * pow(API, B2) * pow(TFa, B3) * pow(pbtemp, B4);
    double a3 = C0 * pow(Deng, C1) * pow(API, C2) * pow(TFa, C3) * pow(pbtemp, C4);

    double Rsr = a1 * pow(pr, a2) + (1. - a1) * pow(pr, a3);
    if (Rsr < 0.)
        return 0.;
    if ((pres * 0.9678411) * 14.69595 > pbtemp)
        return 1.;
    return Rsr;
}

sisprod::AccessoryKind inletSourceKind(int fluidType) {
    if (fluidType == 1)
        return kAccessoryGasInjection;
    if (fluidType == 0)
        return kAccessoryLiquidInjection;
    return kAccessoryMultipleSource;
}

void attachEmptySources(Cel &cell, Cel &inlet) {
    cell.acsr.injm = InjMult(0, 0, 0, inlet.temp, inlet.flui, inlet.fluicol);
    cell.acsr.injl = InjLiq(0, 0, 0, inlet.flui, inlet.fluicol);
    cell.acsr.injg = InjGas(0, 0, inlet.flui, inlet.fluicol);
}

}  // namespace

void SProd::assignPvtSimBubbleTablesToCells() {
    auto assignTables = [&](ProFlu &fluid) {
        fluid.PBPVTSim = tables.PBPVTSim.data();
        fluid.TBPVTSim = tables.TBPVTSim.data();
        fluid.npontosB = static_cast<int>(tables.TBPVTSim.size());
        fluid.corrSat = 4;
        fluid.awaitingSaturationTable = false;
    };
    for (int i = 0; i <= ncel; i++) {
        assignTables(celula[i].flui);
        forEachSourceFluid(celula[i], assignTables);
    }
}

void SProd::loadPvtSimSaturationTables() {
    int ndiv = arq.tabent.npont - 1;
    tables.PBPVTSim = vector<double>(ndiv + 1);
    tables.TBPVTSim = vector<double>(ndiv + 1);
    vector<double> PresPVTSim(ndiv + 1);

    const string dadosMR = arq.pvtsimarq;
    ifstream lendoPVTSim(dadosMR.c_str(), ios_base::in);
    string chave;
    char line[4000];
    lendoPVTSim.get(line, 4000);
    lendoPVTSim >> chave;
    readPvtSimRow(lendoPVTSim, chave, "PRESSURE", PresPVTSim, ndiv,
                  [](double value) { return value / 98068.059233; });
    readPvtSimRow(lendoPVTSim, chave, "BUBBLEPRESSURES", tables.PBPVTSim, ndiv,
                  [](double value) { return value * 0.00014503773800722; });
    readPvtSimRow(lendoPVTSim, chave, "BUBBLETEMPERATURES", tables.TBPVTSim, ndiv,
                  [](double value) { return value; });
    assignPvtSimBubbleTablesToCells();

    FullMtx<double> BolhaTemp(ndiv + 2, 2);
    for (int i = 0; i <= ndiv; i++) {
        BolhaTemp[i][0] = tables.TBPVTSim[i];
        BolhaTemp[i][1] = tables.PBPVTSim[i];
    }
    writeTable(pathPrefixoArqSaida + "perfilBolha", BolhaTemp);

    if (arq.tabRSPB == 1) {
        tables.liviaSolutionGasRatioTable.allocate(ndiv + 2);
        for (int i = 1; i <= ndiv + 1; i++) {
            tables.liviaSolutionGasRatioTable[i][0] = PresPVTSim[i - 1];
            tables.liviaSolutionGasRatioTable[0][i] = tables.TBPVTSim[i - 1];
            for (int j = 1; j <= ndiv + 1; j++) {
                if (tables.TBPVTSim[j - 1] > -10) {
                    tables.liviaSolutionGasRatioTable[i][j] =
                        reducedSolutionGasRatio(tables.liviaSolutionGasRatioTable[i][0],
                                                tables.TBPVTSim[j - 1],
                                                tables.PBPVTSim[j - 1], celula[0].flui);
                } else
                    tables.liviaSolutionGasRatioTable[i][j] = 0;
            }
        }
        FullMtx<double> RSTemp(ndiv + 2, ndiv + 2);
        for (int i = 1; i <= ndiv + 1; i++) {
            RSTemp[i][0] = tables.liviaSolutionGasRatioTable[i][0];
            RSTemp[0][i] = tables.liviaSolutionGasRatioTable[0][i];
            for (int j = 1; j <= ndiv + 1; j++)
                RSTemp[i][j] = tables.liviaSolutionGasRatioTable[i][j] * 6.29 / 35.31467;
        }
        writeTable(pathPrefixoArqSaida + "perfilRSLivia", RSTemp);

        auto pointAtRatioTable = [&](ProFlu &fluid) {
            fluid.TabRSLivia = tables.liviaSolutionGasRatioTable.data();
            fluid.tabRSPB = 1;
        };
        for (int i = 0; i <= ncel; i++) {
            pointAtRatioTable(celula[i].flui);
            forEachSourceFluid(celula[i], pointAtRatioTable);
        }
    }
}

void SProd::generateSaturationTablesFromCorrelations() {
    int ndiv = arq.tabent.npont - 1;
    double pteste = arq.tabent.pmin;
    double tteste = arq.tabent.tmin;
    double dpteste = (arq.tabent.pmax - pteste) / ndiv;
    double dtteste = (arq.tabent.tmax - tteste) / ndiv;
    FullMtx<double> RSTemp(ndiv + 2, ndiv + 2);
    FullMtx<double> PBTemp(ndiv + 2, 2);
    tables.TBPVTSim = vector<double>(ndiv + 1);
    tables.PBPVTSim = vector<double>(ndiv + 1);
    tables.liviaSolutionGasRatioTable.allocate(ndiv + 2);
    double ttestepb = tteste;
    for (int i = 0; i <= ndiv; i++) {
        tables.TBPVTSim[i] = ttestepb;
        tables.PBPVTSim[i] = arq.flup[0].PB(pteste, ttestepb);
        PBTemp[i][0] = tables.TBPVTSim[i];
        PBTemp[i][1] = tables.PBPVTSim[i];
        ttestepb += dtteste;
    }

    for (int i = 1; i <= ndiv + 1; i++) {
        tables.liviaSolutionGasRatioTable[i][0] = pteste;
        RSTemp[i][0] = tables.liviaSolutionGasRatioTable[i][0];
        ttestepb = tteste;
        for (int j = 1; j <= ndiv + 1; j++) {
            tables.liviaSolutionGasRatioTable[0][j] = ttestepb;
            tables.liviaSolutionGasRatioTable[i][j] = arq.flup[0].RS(pteste, ttestepb);
            RSTemp[0][j] = tables.liviaSolutionGasRatioTable[0][j];
            RSTemp[i][j] =
                tables.liviaSolutionGasRatioTable[i][j] * 6.29 / 35.31467;
            ttestepb += dtteste;
        }
        pteste += dpteste;
    }

    writeTable(pathPrefixoArqSaida + "perfilBolha", PBTemp);
    writeTable(pathPrefixoArqSaida + "perfilRSLivia", RSTemp);

    auto pointAtTables = [&](ProFlu &fluid) {
        fluid.PBPVTSim = tables.PBPVTSim.data();
        fluid.TBPVTSim = tables.TBPVTSim.data();
        fluid.npontosB = static_cast<int>(tables.TBPVTSim.size());
        fluid.TabRSLivia = tables.liviaSolutionGasRatioTable.data();
        fluid.tabRSPB = 1;
    };
    for (int i = 0; i <= ncel; i++) {
        pointAtTables(celula[i].flui);
        forEachSourceFluid(celula[i], pointAtTables);
    }

}

void SProd::buildProductionCells(double *compfonte, int *posicfonte, int nfontes) {
    indTramo = -1;
    transient.KontaImprime = 0;
    transient.tempoaberto = 0.;
    transient.tempoabertoini = 0.;
    modoPerm = 0;
    iterperm = 0;
    masChkSup = 0;
    dt = arq.dtmax;
    gasLift.dtInter = arq.dtmax;
    transient.tfinal = arq.tfinal;
    transient.TransMassModel = 0;
    transient.indpigP = 0;
    transient.indpigPini = transient.indpigP;
    transient.reinicia = 0;
    networkCoupling.masChkSupini = 0;
    networkCoupling.betaRev = 0.;
    transient.trackDeng = arq.trackDeng;
    steadySearch.nfluP = arq.nfluP;
    CalcLat = arq.latente;
    if (arq.flashCompleto == 1)
        arq.trackRGO = 1;
    transient.trackRGO = arq.trackRGO;
    const int injPoc = arq.pocinjec + arq.condpocinj.tipoFlui;
    arq.fluc.injPoc = injPoc;
    if (arq.flashCompleto == 1)
        arq.fluc.injPoc = 0;
    (*vg1dSP).localtiny = arq.mono;
    (*vg1dSP).CritCond = arq.critcond;
    networkCoupling.titRev = -1;
    const bool requiresLastCellIpr = injPoc >= 1 && arq.condpocinj.CC != 3 &&
                                     arq.condpocinj.CC != 4 && arq.condpocinj.CC != 5;
    if (requiresLastCellIpr && arq.nipr == 0)
        NumError(
            "O simulador esta no modo Injecao de Agua em uma condicao de contorno que pede uma IPR e nao foi incluido nenhuma IPR no sistema");
    else if (requiresLastCellIpr) {
        int testaIPR = 0;
        for (int i = 0; i < arq.nipr; i++)
            if (arq.IPRS[i].indcel == arq.ncelp - 1)
                testaIPR = 1;
        if (testaIPR == 0)
            NumError(
                "O simulador esta no modo Injecao de Agua em uma condicao de contorno que pede uma IPR e a ultima celula nao contem uma IPR, e necessario neste modo se ter uma IPR na ultima celula");
    }

    if (arq.modelcp > 0)
        arq.geraTabCp();
    if (arq.modelJTL == 1)
        arq.geraTabDrholDt();
    tables.cpg = arq.cpg;
    tables.cpl = arq.cpl;
    tables.drholdT = arq.drholdT;

    tables.zdranP = arq.zdranP;
    tables.dzdpP = arq.dzdpP;
    tables.dzdtP = arq.dzdtP;
    steadySearch.fluiRevRede = arq.flup[0];
    if (arq.flashCompleto == 2)
        steadySearch.fluiRevRede.atualizaPropCompStandard();
    auto bindThermalTables = [&](ProFlu &fluid) {
        fluid.npontos = arq.tabent.npont;
        fluid.cpg = tables.cpg;
        fluid.cpl = tables.cpl;
        fluid.drholdT = tables.drholdT;
        fluid.nfluP = steadySearch.nfluP;
    };
    for (int i = 0; i < arq.nfluP; i++)
        bindThermalTables(arq.flup[i]);
    bindThermalTables(arq.flug);

    arq.fluc.npontos = arq.tabent.npont;
    arq.fluc.RhoInj = arq.RhoInj;
    arq.fluc.ViscInj = arq.ViscInj;
    arq.fluc.CondInj = arq.CondInj;
    arq.fluc.CpInj = arq.CpInj;
    arq.fluc.DrhoDtInj = arq.DrhoDtInj;

    if (arq.modelcp > 0 || arq.modelJTL == 1 || arq.latente > 0 || (arq.pocinjec == 1 && (arq.condpocinj.tipoFlui == 2 || arq.condpocinj.tipoFlui == 3)))
        transient.TransMassModel = arq.transmass;
    arq.geraduto();
    ncel = arq.ncelp - 1;
    temperatura = arq.celp[0].textern;
    steadySearch.tempRev = arq.tempReves;
    productionCells = vector<Cel>(ncel + 1);
    celula = productionCells.data();
    arq.geracelp(celula);
    if (arq.nipr > 0)
        arq.geraipr(celula);
    if (arq.nvalvgas > 0 && arq.lingas > 0)
        arq.gerafgasVGL(celula);
    if (arq.ninjgas > 0)
        arq.gerafgasFonte(celula);
    for (int i = arq.ninjgas; i < arq.ninjgas + nfontes; i++) {
        int iposp = arq.buscaIndiceMeioP(compfonte[i - arq.ninjgas]);
        posicfonte[i - arq.ninjgas] = iposp;
        InjGas injgasMRT(0, 0, arq.flug);
        celula[iposp].acsr.tipo = kAccessoryGasInjection;
        celula[iposp].acsr.injg = injgasMRT;
    }
    if (arq.ninjliq > 0)
        arq.gerafliqFonte(celula);
    if (arq.ninjmass > 0)
        arq.gerafmassFonte(celula);
    if (arq.nfuro > 0)
        arq.geraFuro(celula);
    if (arq.nPoroRad > 0)
        arq.gerafPoroRadFonte(celula);
    if (arq.nPoro2D > 0)
        arq.gerafPoro2DFonte(celula);
}

void SProd::configureInletSourcesAndAccessories(int nfontes) {
    if (celula[0].acsr.tipo != kAccessoryNone && arq.ConContEntrada == 1) {
        // RN-302: The inlet has both a pressure boundary condition and a mass source. Report a warning.
        logger.log(LOGGER_AVISO, LOG_WARN_PARSE_BUSINESS_RULE_VALIDATION,
                   "Foi escolhida uma condicao de contorno de pressao no inicio da tubulacao e foi colocada uma fonte de massa neste inicio, isto pode causar inconsistencias",
                   "", "");
    }
    const bool needsInletSource = (arq.perm == 1 || (*vg1dSP).chaverede > 0) &&
                                  celula[0].acsr.tipo == kAccessoryNone;
    if (needsInletSource) {
        if ((arq.ConContEntrada == 0 && nfontes == 0 && (*vg1dSP).chaverede == 0)) {
            // A zero-rate inlet source allows a steady-state solution when the sources
            // are away from the start of the line.
            celula[0].acsr.tipo = kAccessoryMultipleSource;
            celula[0].acsr.injm = InjMult(0, 0, 0, arq.celp[0].textern, celula[0].flui, celula[0].fluicol);
        } else if ((arq.ConContEntrada == 0 && nfontes == 0 && (*vg1dSP).chaverede > 0) ||
                   arq.CCPres.tit[0] < (1 - (*vg1dSP).localtiny)) {
            celula[0].acsr.tipo = inletSourceKind(arq.tipoFluido);
            attachEmptySources(celula[0], celula[0]);
        } else if (nfontes == 0 || arq.ConContEntrada == 1) {
            attachEmptySources(celula[0], celula[0]);
            celula[0].acsr.injg.seco = 0;
            celula[0].acsr.tipo = inletSourceKind(arq.tipoFluido);
        }
    }
    if (bloq == 1 && celula[1].acsr.tipo == kAccessoryNone) {
        if ((*vg1dSP).fluidoRede == 1)
            celula[1].acsr.tipo = kAccessoryLiquidInjection;
        else if ((*vg1dSP).fluidoRede == 0)
            celula[1].acsr.tipo = kAccessoryGasInjection;
        else
            celula[1].acsr.tipo = kAccessoryMultipleSource;
        attachEmptySources(celula[1], celula[0]);
    } else if (bloq == 1) {
        logger.log(LOGGER_AVISO, LOG_WARN_PARSE_BUSINESS_RULE_VALIDATION,
                   "Foi escolhida uma condicao de bloqueio que afeta este tramo, para que a selecao de fontes seja"
                   "feita corretamente, e necessario que a segunda celula do tramo nao tenha fontes catalogadas",
                   "", "");
    }
    if (arq.nbcs > 0)
        arq.gerafBCS(celula);
    if (arq.nmultibcs > 0)
        arq.gerafmultiBCS(celula);
    if (arq.nbvol > 0)
        arq.gerafBVOL(celula);
    if (arq.ndpreq > 0)
        arq.geraDPReq(celula);
    if (arq.ncalor > 0)
        arq.geraFonteCalor(celula);
    if (arq.master1.posic > 0.)
        arq.geraMaster1(celula);
    else {
        int verifica = 0;
        double Lverifica = 0.5 * celula[verifica].dx;
        while (celula[verifica].acsr.tipo != kAccessoryNone) {
            verifica++;
            Lverifica += 0.5 * (celula[verifica].dx + celula[verifica - 1].dx);
        }
        arq.master1.posic = verifica;
        arq.master1.comp = Lverifica;
        arq.geraMaster1(celula);
    }
    if (arq.nvalv > 0)
        arq.geraValv(celula);
    arq.gerapresfim(presfim, gasLift.pGSup);
    transient.pGSupIni = gasLift.pGSup;
    chokeSup = choke(1., 1.);
    gasLift.chokeInj = ChokeGas();
    arq.gerachokesup(chokeSup);
    if (arq.npig > 0) {
        transient.receb = vector<int>(arq.npig);
        for (int i = 0; i < arq.npig; i++)
            transient.receb[i] = arq.pig[i].receb;
    }
}

void SProd::buildGasLiftLine() {
    if (arq.lingas == 0)
        gasLift.ncelGas = 0;
    else if (arq.lingas > 0) {
        gasLift.ncelGas = arq.ncelg - 1;
        gasLift.celInter = arq.celdescarga;
        gasLift.gasCells = vector<CelG>(gasLift.ncelGas + 1);
        gasLift.celulaG = gasLift.gasCells.data();
        arq.geracelg(gasLift.celulaG);
        arq.geraMaster2(gasLift.celulaG);
        arq.gerachokeinj(gasLift.chokeInj);
        if (arq.nvalvgas > 0) {
            gasLift.chokeVGL = vector<ChokeGas>(arq.nvalvgas);
            gasLift.posicVGLP = vector<int>(arq.nvalvgas);
            gasLift.posicVGLG = vector<int>(arq.nvalvgas);
        }
        for (int i = 0; i < arq.nvalvgas; i++) {
            auto &valve = arq.valvgl[i];
            double diaG = valve.diagarg;
            double presEstag = gasLift.celulaG[valve.posicG].pres;
            double tempEstag = gasLift.celulaG[valve.posicG].temp;
            double presGarg = celula[valve.posicP].pres;
            gasLift.posicVGLP[i] = valve.posicP;
            gasLift.posicVGLG[i] = valve.posicG;
            auto &gasCell = gasLift.celulaG[gasLift.posicVGLG[i]];
            gasCell.vgl = 1;
            if (valve.tipo == 2) {
                valve.frec = 0.;
                valve.cd = 1.;
            }
            double throatArea = std::numbers::pi * diaG * diaG / 4.;
            auto &valveChoke = gasLift.chokeVGL[i];
            valveChoke = ChokeGas(arq.flug, throatArea,
                                  valve.diaexter, valve.cd, presEstag, presGarg,
                                  tempEstag, valve.frec, valve.tipo,
                                  throatArea / valve.razarea,
                                  valve.pcali, valve.tcali, valve.cdLiq, valve.frecLiq);
            gasCell.pEstag = valveChoke.presEstag;
            gasCell.tEstag = valveChoke.tempEstag;
            gasCell.pGarg = valveChoke.presGarg;
            gasCell.tGarg = valveChoke.tempGarg;
            gasCell.qGarg = valveChoke.qGarg;
            gasCell.areaGarg = valveChoke.areagarg;
        }
        for (int i = 0; i <= gasLift.ncelGas; i++) {
            gasLift.celulaG[i].celInter = &gasLift.celInter;
            gasLift.celulaG[i].razInter = 1.;
            gasLift.celulaG[i].razInterIni = 1.;
            if (i >= gasLift.celInter) {
                gasLift.celulaG[i].razInter = 0.;
                gasLift.celulaG[i].razInterIni = 0.;
            }
        }
    }
}

void SProd::validateSetupAndApplyInitialState() {
    const bool hasInletMassSource = celula[0].acsr.tipo == kAccessoryGasInjection ||
                                    celula[0].acsr.tipo == kAccessoryLiquidInjection ||
                                    celula[0].acsr.tipo == kAccessoryInflowPerformance ||
                                    celula[0].acsr.tipo == kAccessoryMultipleSource ||
                                    celula[0].acsr.tipo == kAccessoryRadialPorous ||
                                    celula[0].acsr.tipo == kAccessoryPorous2D;
    if (!hasInletMassSource) {
        if (arq.perm == 0 && arq.ConContEntrada == 0) {
            // RN-300: No source is defined in the first production system cell. Report a warning.
            logger.log(LOGGER_AVISO, LOG_WARN_PARSE_BUSINESS_RULE_VALIDATION,
                       "Nao existe nenhuma fonte na primeira celula do sistema de producao, esta nao e a condicao mais adequada para a simulacao transiente, problemas podem ocorrer nesta situacao, embora nao seja impeditivo para o modo",
                       "", "");
        } else {
            // RN-301: No source is defined in the first production system cell
            // under steady-state conditions. Report a failure.
            NumError("Nao existe nenhuma fonte na primeira celula do sistema de producao, no modo permanente esta e uma condicao necessaria");
        }
    }

    if (arq.descarga == 1 && celula[0].acsr.tipo != kAccessoryInflowPerformance) {
        NumError(
            "Nao existe nenhuma IPR na primeira celula do sistema de producao, no modo descarga de gas lift esta e uma condicao necessaria");
    }
    if (arq.descarga == 1) {
        HidroDescargaG();
        HidroDescargaP();
    }

    arq.geraevento(noinicial, noextremo);
    if (arq.saidaClassica == 1 && (arq.transiente == 1 || (*vg1dSP).chaveredeT == 1)) {
        cout << "------------------------------------------   Eventos no Tramo -------------------------------------------" << endl;
        int contaImp = 0;
        for (const auto &event : arq.logevento)
            if (event.descricao != "Gravando Perfil Linha de Producao" && event.descricao != "Gravando Perfil Linha de Gas") {
                cout << contaImp << "  momento = " << event.instante << " segundos " << " tipo de evento = " << event.descricao << endl;
                contaImp++;
            }
    }

    if (arq.pocinjec == 0 && arq.perm == 1 && ((*vg1dSP).chaverede == 0 || noextremo == 1) && arq.ConContEntrada != 2 && arq.psep.pres[0] < -1e6) {
        NumError("sem pressao a jusante como condição de contorno para um tramo onde esta condicao é necessaria ");
    }

    if ((celula[ncel].acsr.tipo != kAccessoryNone || celula[ncel - 1].acsr.tipo != kAccessoryNone) && arq.transiente == 1) {
        NumError("As duas celulas finais não devem ter acessorios, estas duas celulas devem ser preservadas, principalmente para simulacoes transientes ");
    }

    (*vg1dSP).lixo5 = 0.;
    (*vg1dSP).contador = 0;
    if (arq.pocinjec == 0) {
        arq.atualiza(noinicial, noextremo, derivaAnel, chokeSup, gasLift.chokeInj, celula, gasLift.celulaG,
                     gasLift.pGSup, temperatura, gasLift.presiniG, gasLift.tempiniG,
                     presE, tempE, titE, betaE, (*vg1dSP).lixo5, dt);
        transient.pGSupIni = gasLift.pGSup;
        if (chokeSup.AreaGarg >= 0.6 * celula[ncel - 1].duto.area) {
            transient.aberto = 1;
        } else {
            transient.aberto = 0;
        }
        transient.abertoini = 1;
    }

    networkCoupling.tempSup = celula[ncel].temp;

    tGSup = celula[ncel].calor.Textern1;
}

void SProd::buildDynamicTablesAndInclinations() {
    if (arq.tabelaDinamica == 1) {
        tables.tabDin.push_back(tabelaDinamica());
        for (int i = 1; i < ncel; i++) {
            const bool startsTableSegment = celula[i].acsr.tipo == kAccessoryGasInjection ||
                                            celula[i].acsr.tipo == kAccessoryLiquidInjection ||
                                            celula[i].acsr.tipo == kAccessoryInflowPerformance ||
                                            celula[i].acsr.tipo == kAccessoryMultipleSource ||
                                            celula[i].acsr.tipo == kAccessoryLeak ||
                                            celula[i].acsr.tipo == kAccessoryRadialPorous ||
                                            celula[i].acsr.tipo == kAccessoryPorous2D;
            if (startsTableSegment) {
                tabelaDinamica temp;
                temp.celIni = i + 1;
                tables.tabDin.back().celFim = i;
                tables.tabDin.push_back(temp);
            }
        }
        tables.tabDin.back().celFim = ncel;
    }

    celula[0].angEsq = celula[0].duto.teta;
    for (int i = 1; i <= ncel; i++) {
        if (fabs(celula[i].duto.teta) < 1e-10)
            celula[i].angEsq = celula[i - 1].angEsq;
        else
            celula[i].angEsq = celula[i].duto.teta;
    }
    celula[ncel].angEsq = celula[ncel].duto.teta;
    for (int i = ncel - 1; i >= 0; i--) {
        if (fabs(celula[i].duto.teta) < 1e-10)
            celula[i].angDir = celula[i + 1].angDir;
        else
            celula[i].angDir = celula[i].duto.teta;
    }
}

void SProd::configureLatentHeat() {
    CalcLat = arq.latente;
    if (arq.latente <= 0 || arq.flashCompleto != 0)
        return;

    const string dadosMR = arq.pvtsimarq;
    ifstream lendoPVTSim(dadosMR.c_str(), ios_base::in);
    string chave;
    char *tenta;
    double testatok;
    int ndiv = arq.tabent.npont - 1;

    FullMtx<double> HLatTemp(ndiv + 2, ndiv + 2);
    char line[4000];
    lendoPVTSim.get(line, 4000);
    tenta = strtok(line, " ,()=");
    while (strcmp(tenta, "PHASE") != 0) {
        tenta = strtok(NULL, " ,()=");
    }
    tenta = strtok(NULL, " ,()=");
    int lacoleitura = 12;
    if (strcmp(tenta, "THREE") == 0)
        lacoleitura = 18;

    vector<double> presPVTSim(ndiv + 1);
    vector<double> tempPVTSim(ndiv + 1);
    readPvtSimRow(lendoPVTSim, chave, "PRESSURE", presPVTSim, ndiv,
                  [](double value) { return value * 1.01971621e-5; });
    readPvtSimRow(lendoPVTSim, chave, "TEMPERATURE", tempPVTSim, ndiv, [](double value) { return value; });

    for (int i = 1; i <= ndiv + 1; i++) {
        HLatTemp[i][0] = presPVTSim[i - 1];
        for (int j = 1; j <= ndiv + 1; j++) {
            HLatTemp[0][j] = tempPVTSim[j - 1];
            while (chave != "POINT")
                lendoPVTSim >> chave;
            lendoPVTSim.get(line, 4000);
            tenta = strtok(line, " ,()=");
            for (int kontaPVT = 0; kontaPVT < lacoleitura; kontaPVT++) {
                tenta = strtok(NULL, " ,");
                testatok = atof(tenta);
            }
            tenta = strtok(NULL, " ,");
            testatok = atof(tenta);
            HLatTemp[i][j] = testatok;
            tenta = strtok(NULL, " ,");
            testatok = atof(tenta);
            HLatTemp[i][j] -= testatok;
            if (i == ndiv + 1 && j == ndiv + 1)
                break;
            while (chave != "PVTTABLE")
                lendoPVTSim >> chave;
        }
    }
    lendoPVTSim.close();
    tables.latentHeatTable.allocate(ndiv + 2);
    for (int i = 0; i < ndiv + 2; i++) {
        for (int j = 0; j < ndiv + 2; j++)
            tables.latentHeatTable[i][j] = HLatTemp[i][j];
    }
    string tmp = pathPrefixoArqSaida + "perfilLatente.dat";
    writeTable(tmp, HLatTemp);
    // unless this is an injection-well (POCO_INJETOR) simulation
    if (arq.tipoSimulacao != tipoSimulacao_t::poco_injetor) {
        arqRelatorioPerfis << tmp.c_str() << endl;
        arqRelatorioPerfis.flush();
    }
}

void SProd::applyDensityCorrectionsAndInletFluid() {
    for (int i = 0; i <= ncel; i++) {
        if (arq.corrDeng == 0) {
            celula[i].flui.rDgD = 1.;
            celula[i].flui.rDgL = 1.;
            celula[i].flui.PCis = celula[i].flui.PC;
            celula[i].flui.TCis = celula[i].flui.TC;
            forEachSourceFluid(celula[i], [](ProFlu &fluid) {
                fluid.rDgD = 1.;
                fluid.rDgL = 1.;
            });
        } else {
            celula[i].flui.razDegD(celula[i].pres, celula[i].temp);
            celula[i].flui.rzDegL(celula[i].pres, celula[i].temp);
            celula[i].flui.PcTcIS();
            // Only the source fluid itself is corrected; the cells inside porous
            // media keep their ratios, and a radial porous source is not corrected.
            acessorio &source = celula[i].acsr;
            ProFlu *sourceFluid = nullptr;
            if (source.tipo == kAccessoryLiquidInjection)
                sourceFluid = &source.injl.FluidoPro;
            else if (source.tipo == kAccessoryInflowPerformance)
                sourceFluid = &source.ipr.FluidoPro;
            else if (source.tipo == kAccessoryMultipleSource)
                sourceFluid = &source.injm.FluidoPro;
            else if (source.tipo == kAccessoryPorous2D)
                sourceFluid = &source.poroso2D.dados.flup;
            if (sourceFluid != nullptr) {
                sourceFluid->razDegD(celula[i].pres, celula[i].temp);
                sourceFluid->rzDegL(celula[i].pres, celula[i].temp);
            }
        }
    }

    if (celula[0].acsr.tipo == kAccessoryGasInjection) {
        celula[0].flui = celula[0].acsr.injg.FluidoPro;
    } else if (celula[0].acsr.tipo == kAccessoryLiquidInjection) {
        celula[0].flui = celula[0].acsr.injl.FluidoPro;
    } else if (celula[0].acsr.tipo == kAccessoryInflowPerformance) {
        celula[0].flui = celula[0].acsr.ipr.FluidoPro;
    } else if (celula[0].acsr.tipo == kAccessoryMultipleSource) {
        celula[0].flui = celula[0].acsr.injm.FluidoPro;
    } else if (celula[0].acsr.tipo == kAccessoryRadialPorous) {
        celula[0].flui = celula[0].acsr.radialPoro.flup;
        celula[0].flui.razDegD(celula[0].pres, celula[0].temp);
    } else if (celula[0].acsr.tipo == kAccessoryPorous2D) {
        celula[0].flui = celula[0].acsr.poroso2D.dados.flup;
        celula[0].flui.razDegD(celula[0].pres, celula[0].temp);
    }
}

void SProd::allocateEventProfileAndTrendArrays() {
    for (int i = 0; i < ncel; i++) {
        if (celula[i].calor.difus2D == 1) {
            transient.indCelPoisson2D.push_back(i);
        }
    }

    transient.abreM1 = vector<double>(arq.eventoabre);
    transient.fechaM1 = vector<double>(arq.eventofecha);
    for (int i = 0; i < arq.eventoabre; i++)
        transient.abreM1[i] = arq.Tevento[i];
    for (int i = 0; i < arq.eventofecha; i++)
        transient.fechaM1[i] = arq.Teventof[i];

    if (arq.nperfistransp > 0) {
        trends.ncelperftransp = vector<int>(arq.nperfistransp);
        for (int i = 0; i < arq.nperfistransp; i++) {
            int posiccel = arq.proftransp.posic[i];
            trends.ncelperftransp[i] = celula[posiccel].calor.nglobal;
        }
    }
    if (arq.nperfistransg > 0 && arq.lingas > 0) {
        trends.ncelperftransg = vector<int>(arq.nperfistransg);
        for (int i = 0; i < arq.nperfistransg; i++) {
            int posiccel = arq.proftransg.posic[i];
            trends.ncelperftransg[i] = gasLift.celulaG[posiccel].calor.nglobal;
        }
    }

    if ((*vg1dSP).chaverede == 0)
        (*vg1dSP).TmaxR = arq.tfinal;
    if (arq.ntendp > 0) {
        trends.productionTrendSet.allocate(
            arq.ntendp,
            [&](int i) -> int { return 1 + 1 + ceil((*vg1dSP).TmaxR / arq.trendp[i].dt); },
            [&](int i) { return arq.nvartrendp[i] + 2; }, [&](int i) { return arq.nvartrendp[i] + 1; },
            trends.MatTrendP, trends.resettrend, trends.ntrend,
            trends.ntrendB);
    }
    if (arq.ntendg > 0) {
        trends.gasTrendSet.allocate(
            arq.ntendg, [&](int i) -> int { return 1 + 1 + ceil((*vg1dSP).TmaxR / arq.trendg[i].dt); },
            [&](int i) { return arq.nvartrendg[i] + 2; }, [&](int i) { return arq.nvartrendg[i] + 1; },
            trends.MatTrendG, trends.resettrendg, trends.ntrendg, trends.ntrendgB);
    }
    if (arq.ntendtransp > 0) {
        trends.productionWallTrendSet.allocate(
            arq.ntendtransp, [&](int i) -> int { return 1 + 1 + ceil((*vg1dSP).TmaxR / arq.trendtransp[i].dt); },
            [](int) { return 2; }, [](int) { return 2; }, trends.MatTrendTransP,
            trends.resettrendtrans, trends.productionWallTrendCounts,
            trends.productionWallTrendBufferedCounts);
    }
    if (arq.ntendtransg > 0) {
        trends.gasWallTrendSet.allocate(
            arq.ntendtransg, [&](int i) -> int { return 1 + 1 + ceil((*vg1dSP).TmaxR / arq.trendtransg[i].dt); },
            [](int) { return 2; }, [](int) { return 2; }, trends.MatTrendTransG, trends.resettrendtransg,
            trends.gasWallTrendCounts, trends.gasWallTrendBufferedCounts);
    }
}

void SProd::initializeProfileOutputState() {
    if (arq.AP == 0) {
        if (arq.nperfisp > 0) {
            arq.imprimeProfile(celula, flut, (*vg1dSP).lixo5, indTramo);
        }
        if (arq.nperfisg > 0 && arq.lingas > 0) {
            arq.imprimeProfileG(gasLift.celulaG, flutG, (*vg1dSP).lixo5, indTramo);
        }
        if (arq.nperfistransp > 0) {
            arq.imprimeProfileTrans(celula, trends.ncelperftransp.data(), (*vg1dSP).lixo5, indTramo);
        }
        if (arq.nperfistransg > 0 && arq.lingas > 0) {
            arq.imprimeProfileTransG(gasLift.celulaG, trends.ncelperftransg.data(), (*vg1dSP).lixo5, indTramo);
        }
    }
    trends.kontaTempoProf = 0;
    trends.kontaTempoProfG = 0;
    if (arq.nperfisp > 0) {
        if (arq.profp.tempo[0] <= 0 + (*vg1dSP).localtiny)
            trends.kontaTempoProf++;
    }
    if (arq.nperfisg > 0 && arq.lingas > 0) {
        if (arq.profg.tempo[0] <= 0 + (*vg1dSP).localtiny)
            trends.kontaTempoProfG++;
    }
    trends.kontaTempoTransProf = 0;
    trends.kontaTempoTransProfG = 0;
    if (arq.nperfistransp > 0) {
        if (arq.proftransp.tempo[0] <= 0 + (*vg1dSP).localtiny)
            trends.kontaTempoTransProf++;
    }
    if (arq.nperfistransg > 0 && arq.lingas > 0) {
        if (arq.proftransg.tempo[0] <= 0 + (*vg1dSP).localtiny)
            trends.kontaTempoTransProfG++;
    }
}

void SProd::writeInitialEventLog() {
    ostringstream saidaLog;
    saidaLog << pathPrefixoArqSaida << "LogEvento" << ".dat";
    tmpLog = saidaLog.str();
    // if it's not a simulation POCO_INJETOR
    if (arq.tipoSimulacao != tipoSimulacao_t::poco_injetor) {
        transient.contaLog = 0;
        int nevent = arq.logevento.size();
        while (fabs(arq.logevento[transient.contaLog].instante - (*vg1dSP).lixo5) < dt &&
               transient.contaLog < nevent) {
            time_t now = time(0);
            tm *ltm = localtime(&now);
            ofstream escreveIni(tmpLog.c_str(), ios_base::app);
            escreveIni << "Evento Externo = ";
            escreveIni << arq.logevento[transient.contaLog].instante << " ; ";
            escreveIni << arq.logevento[transient.contaLog].duracao << " ; ";
            escreveIni << arq.logevento[transient.contaLog].descricao << " ; ";
            escreveIni << "datahora = ";
            escreveIni << ltm->tm_mday << "/";
            escreveIni << 1 + ltm->tm_mon << "/";
            escreveIni << 1900 + ltm->tm_year << " ";
            escreveIni << 0 + ltm->tm_hour << ":";
            escreveIni << 0 + ltm->tm_min << ":";
            escreveIni << 0 + ltm->tm_sec;
            escreveIni << endl;
            transient.contaLog++;
            escreveIni.close();
        }
    }
}

void SProd::resetCouplingAndOutputState() {
    gasLift.annulusThermalCoupling = 0;

    if (arq.lingas > 0) {
        gasLift.AnulaColunaIni = arq.anulcoluini();
        gasLift.AnulaColunaFim = arq.anulcolufim();
        gasLift.ColunaAnulaIni = arq.coluanulini();
        gasLift.ColunaAnulaFim = arq.coluanulfim();
        if (gasLift.ColunaAnulaFim == -1) {
            gasLift.ColunaAnulaFim = 0;
            gasLift.AnulaColunaFim--;
        }
        if (gasLift.AnulaColunaIni >= 0 && gasLift.AnulaColunaFim >= 0 && gasLift.ColunaAnulaIni >= 0 &&
            gasLift.ColunaAnulaFim >= 0)
            gasLift.annulusThermalCoupling = 1;
    }

    networkCoupling.primaryThermalCoupling = 0;
    networkCoupling.secondaryThermalCoupling = 0;
    networkCoupling.SecPrimIniRedeP = 0;
    networkCoupling.SecPrimFimRedeP = 0;
    networkCoupling.PrimSecIniRedeP = 0;
    networkCoupling.PrimSecFimRedeP = 0;

    initializeProfileOutputState();
    writeInitialEventLog();

    transient.menorDx = 1e10;
    for (int i = 0; i <= ncel; i++) {
        if (celula[i].dx < transient.menorDx)
            transient.menorDx = celula[i].dx;
        if (i > 0)
            celula[i].razdxTM = celula[i - 1].dx / (celula[i - 1].dx + celula[i].dx);
        if (i > 1)
            celula[i].razdxTM0 = celula[i - 2].dx / (celula[i - 1].dx + celula[i - 2].dx);
    }

    if (arq.nCelUnit>0) {
    	for(int iCelU=0;iCelU<arq.nCelUnit;iCelU++){
    		trends.kontaTempoCelUni.push_back(0);
    	}
    }

    transient.kSP = 0;
    transient.indevento = 1;
    transient.mult = 0.8;
    transient.presMedMov = 0.;
    transient.jMedMov = 0.;
    transient.tMedMov = 60.;
    transient.ktMedMov = 0.;
    transient.pTotal = 0.;
    transient.jTotal = 0.;
    transient.alfTotal = 0.;
}

void SProd::buildAxisymmetricThermalCoupling() {
    if (arq.pocoTermAxiSim != 1 || arq.nAxiSim <= 0)
        return;

    vector<double> cellLengths(arq.nAxiSim);
    vector<double> geothermalTemperatures(arq.nAxiSim);
    vector<double> innerDiameters(arq.nAxiSim);
    vector<double> interfaceTemperatures(arq.nAxiSim);
    for (int iAxiSim = 0; iAxiSim < arq.nAxiSim; iAxiSim++) {
        cellLengths[iAxiSim] = arq.dxAxiSim[iAxiSim];
        geothermalTemperatures[iAxiSim] = arq.geoTermAxiSim[iAxiSim];
        innerDiameters[iAxiSim] = arq.diamAxiSim[iAxiSim];
        if (arq.anulAxiSim == 0) {
            auto &cell = celula[arq.indAxiSim[iAxiSim]];
            cell.calor.calcResGlobAxiSim();
            arq.resGlobAxiSim[iAxiSim] = cell.calor.resGlobAxiSim;
        } else {
            auto &cell = gasLift.celulaG[arq.indAxiSim[iAxiSim]];
            cell.calor.calcResGlobAxiSim();
            arq.resGlobAxiSim[iAxiSim] = cell.calor.resGlobAxiSim;
        }
        interfaceTemperatures[iAxiSim] = celula[arq.indAxiSim[iAxiSim]].temp;
    }
    axisymmetricThermalSolver = solverPAxiSim(
        vg1dSP, arq.pocoAxiSimJson, arq.resGlobAxiSim,
        interfaceTemperatures.data(), innerDiameters.data(), cellLengths.data(),
        arq.nAxiSim, geothermalTemperatures.data(), arq.formacPoc[0].tempo);
}

void SProd::montasistema(double *compfonte, int *posicfonte, int nfontes) {
    try {
        buildProductionCells(compfonte, posicfonte, nfontes);
        configureInletSourcesAndAccessories(nfontes);
        buildGasLiftLine();
        buildAxisymmetricThermalCoupling();
        validateSetupAndApplyInitialState();
        buildDynamicTablesAndInclinations();
        configureLatentHeat();
        if (celula[0].flui.awaitingSaturationTable) {
            loadPvtSimSaturationTables();
        } else if (arq.tabRSPB == 1) {
            generateSaturationTablesFromCorrelations();
        }
        applyDensityCorrectionsAndInletFluid();
        allocateEventProfileAndTrendArrays();
        resetCouplingAndOutputState();
    } catch (exception &excInt) {
        cout << "EXCECAO INESPERADA: " << excInt.what() << endl;
        // report the failure
        logger.log(LOGGER_FALHA, LOG_ERR_UNEXPECTED_EXCEPTION, "", "", excInt.what());
        // write the log file
        logger.writeOutputLog();
        // end the application
        exit(logger.codigoSaida());
    }
}
