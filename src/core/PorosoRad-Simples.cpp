/*
 * TrocaCalor.cpp
 *
 *  Created on: 24/04/2014
 *      Author: bwz1
 */

#define _USE_MATH_DEFINES // para M_PI
#include "PorosoRad-Simples.h"
#include "Matriz.h"
#include "Vetor.h"
#include "UnitConversions.h"
#include <algorithm>
#include <fstream>
#include <math.h>
#include <stdlib.h>

using namespace std;

// FunÃ§Ã£o auxiliar para ler uma linha "lÃ³gica" com continuaÃ§Ãµes com barra invertida (\)
std::string PorosRadSimp::ler_linha_continua(std::ifstream& in) {
	std::string linha, temp;
	while (std::getline(in, temp)) {
		// Remove espaÃ§os e caracteres de fim de linha (como \r)
		temp.erase(std::find_if(temp.rbegin(), temp.rend(),
			[](unsigned char ch) { return !std::isspace(ch); }).base(), temp.end());

		if (!temp.empty() && temp.back() == '\\') {
			temp.pop_back(); // Remove o '\'
			linha += temp;
		} else {
			linha += temp;
			break;
		}
	}
	return linha;
}

PorosRadSimp::PorosRadSimp() {
    iniciaVariaveis();
}

PorosRadSimp::PorosRadSimp(string nomeArquivoEntrada, SimulationContext *Vvg1dSP) {
    iniciaVariaveis();
    lerDados(nomeArquivoEntrada);
    double *vkx = 0;
    double *vky = 0;
    double *vporo = 0;
    double *vcompRoc = 0;
    vg1dSP = Vvg1dSP;
    if (corte.ncam > 0) {
        int cam = corte.ncam;
        vkx = new double[cam];
        for (int j = 0; j < cam; j++)
            vkx[j] = mat[corte.indmat[j]].kX;
        vky = new double[cam];
        for (int j = 0; j < cam; j++)
            vky[j] = mat[corte.indmat[j]].kX;
        vporo = new double[cam];
        for (int j = 0; j < cam; j++)
            vporo[j] = mat[corte.indmat[j]].poro;
        vcompRoc = new double[cam];
        for (int j = 0; j < cam; j++)
            vcompRoc[j] = mat[corte.indmat[j]].compRoc;
    }

    dutosMRT = DadosGeoPoro(corte.a, corte.b, corte.ncam, vkx, corte.diam, vky, vporo, vcompRoc);
    int *vncamada = 0;
    double *vdrcamada = 0;
    double **vPcamada = 0;
    double **vsO = 0;
    double **vsW = 0;
    if (dutosMRT.ncamadas > 0) {
        vncamada = new int[dutosMRT.ncamadas];
        for (int i = 0; i < dutosMRT.ncamadas; i++)
            vncamada[i] = corte.discre[i];
        vdrcamada = new double[dutosMRT.ncamadas];
        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            if (i > 0)
                vdrcamada[i] = 0.5 * (dutosMRT.diamC[i] - dutosMRT.diamC[i - 1]) / vncamada[i];
            else
                vdrcamada[0] = 0.5 * (dutosMRT.diamC[0] - dutosMRT.a) / vncamada[0];
        }
        vPcamada = new double *[dutosMRT.ncamadas];
        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            vPcamada[i] = new double[vncamada[i] + 1];
        }

        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            for (int j = 0; j <= vncamada[i]; j++)
                vPcamada[i][j] = pRes[0];
        }
        vsO = new double *[dutosMRT.ncamadas];
        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            vsO[i] = new double[vncamada[i] + 1];
        }

        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            for (int j = 0; j <= vncamada[i]; j++)
                vsO[i][j] = satFRes[0];
        }
        vsW = new double *[dutosMRT.ncamadas];
        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            vsW[i] = new double[vncamada[i] + 1];
        }

        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            for (int j = 0; j <= vncamada[i]; j++)
                vsW[i][j] = satARes[0];
        }
    }

    int perm = -1;
    pInt = pW.val[0];

    geom = dutosMRT;
    permanente = perm;
    lenth = geom.ncamadas;
    he = 0.;
    hi = 0.;

    fluxIni = 0.;
    fluxFim = 0.;
    fluxIniA = 0.;
    fluxFimA = 0.;
    fluxIniG = 0.;
    fluxFimG = 0.;
    resGlob = 0.;
    resFim = 0.000001;

    condiTparede = 0;

    zD0 = corte.zDatum0 - zDatumRef;
    zD1 = corte.zDatum1 - zDatumRef;

    dh = espessuraRes;
    dtL = 0.;

    sFRes = satFRes[0];
    sWRes = satARes[0];
    sWPoc = AguaLivreFracPoc[0];

    satConata = satAconat;
    ip = ippoco;
    pBolha = 1000.;

    if (lenth > 0) {
        ncamada = new int[lenth];
        for (int i = 0; i < lenth; i++)
            ncamada[i] = vncamada[i];
        drcamada = new double[lenth];
        for (int i = 0; i < lenth; i++)
            drcamada[i] = vdrcamada[i];

        ncel = 1;
        for (int icam = 0; icam < geom.ncamadas; icam++) {
            for (int idisc = 1; idisc <= ncamada[icam]; idisc++) {
                ncel++;
            }
        }

        nglobal = 1;
        for (int i = 0; i < geom.ncamadas; i++)
            nglobal += ncamada[i];

        Pint = pW.val[0];
        presRes = pRes[0];
        presRes2 = pRes2;
        dt = temp.dtmax[0];

        geraCel(vPcamada, vsO, vsW, satFRes[0], satARes[0]);
    }
    if (corte.ncam > 0) {
        delete[] vkx;
        delete[] vky;
        delete[] vporo;
        delete[] vcompRoc;
    }

    if (dutosMRT.ncamadas > 0) {
        delete[] vncamada;
        delete[] vdrcamada;
        for (int i = 0; i < dutosMRT.ncamadas; i++)
            delete[] vPcamada[i];
        delete[] vPcamada;
        delete[] vsO;
        delete[] vsW;
    }
}

PorosRadSimp::PorosRadSimp(const PorosRadSimp &vPorosRadSimp) {
    iniciaVariaveis();
    vg1dSP = vPorosRadSimp.vg1dSP;
    lerDados(vPorosRadSimp.entrada);
    double *vkx = 0;
    double *vky = 0;
    double *vporo = 0;
    double *vcompRoc = 0;
    if (corte.ncam > 0) {
        int cam = corte.ncam;
        vkx = new double[cam];
        for (int j = 0; j < cam; j++)
            vkx[j] = mat[corte.indmat[j]].kX;
        vky = new double[cam];
        for (int j = 0; j < cam; j++)
            vky[j] = mat[corte.indmat[j]].kX;
        vporo = new double[cam];
        for (int j = 0; j < cam; j++)
            vporo[j] = mat[corte.indmat[j]].poro;
        vcompRoc = new double[cam];
        for (int j = 0; j < cam; j++)
            vcompRoc[j] = mat[corte.indmat[j]].compRoc;
    }

    dutosMRT = DadosGeoPoro(corte.a, corte.b, corte.ncam, vkx, corte.diam, vky, vporo, vcompRoc);
    int *vncamada = 0;
    double *vdrcamada = 0;
    double **vPcamada = 0;
    double **vsO = 0;
    double **vsW = 0;
    if (dutosMRT.ncamadas > 0) {
        vncamada = new int[dutosMRT.ncamadas];
        for (int i = 0; i < dutosMRT.ncamadas; i++)
            vncamada[i] = corte.discre[i];
        vdrcamada = new double[dutosMRT.ncamadas];
        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            if (i > 0)
                vdrcamada[i] = 0.5 * (dutosMRT.diamC[i] - dutosMRT.diamC[i - 1]) / vncamada[i];
            else
                vdrcamada[0] = 0.5 * (dutosMRT.diamC[0] - dutosMRT.a) / vncamada[0];
        }
        vPcamada = new double *[dutosMRT.ncamadas];
        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            vPcamada[i] = new double[vncamada[i] + 1];
        }

        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            for (int j = 0; j <= vncamada[i]; j++)
                vPcamada[i][j] = pRes[0];
        }
        vsO = new double *[dutosMRT.ncamadas];
        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            vsO[i] = new double[vncamada[i] + 1];
        }

        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            for (int j = 0; j <= vncamada[i]; j++)
                vsO[i][j] = satFRes[0];
        }
        vsW = new double *[dutosMRT.ncamadas];
        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            vsW[i] = new double[vncamada[i] + 1];
        }

        for (int i = 0; i < dutosMRT.ncamadas; i++) {
            for (int j = 0; j <= vncamada[i]; j++)
                vsW[i][j] = satARes[0];
        }
    }

    int perm = -1;

    pInt = pW.val[0];

    geom = dutosMRT;
    permanente = perm;
    lenth = geom.ncamadas;
    he = 0.;
    hi = 0.;

    fluxIni = 0.;
    fluxFim = 0.;
    fluxIniA = 0.;
    fluxFimA = 0.;
    fluxIniG = 0.;
    fluxFimG = 0.;
    resGlob = 0.;
    resFim = 0.000001;

    condiTparede = 0;

    zD0 = corte.zDatum0 - zDatumRef;
    zD1 = corte.zDatum1 - zDatumRef;

    dh = espessuraRes;
    dtL = 0.;

    sFRes = satFRes[0];
    sWRes = satARes[0];
    sWPoc = AguaLivreFracPoc[0];

    satConata = satAconat;
    ip = ippoco;

    if (lenth > 0) {
        ncamada = new int[lenth];
        for (int i = 0; i < lenth; i++)
            ncamada[i] = vncamada[i];
        drcamada = new double[lenth];
        for (int i = 0; i < lenth; i++)
            drcamada[i] = vdrcamada[i];

        ncel = 1;
        for (int icam = 0; icam < geom.ncamadas; icam++) {
            for (int idisc = 1; idisc <= ncamada[icam]; idisc++) {
                ncel++;
            }
        }

        nglobal = 1;
        for (int i = 0; i < geom.ncamadas; i++)
            nglobal += ncamada[i];

        Pint = pW.val[0];
        presRes = pRes[0];
        presRes2 = pRes2;
        dt = temp.dtmax[0];

        geraCel(vPcamada, vsO, vsW, satFRes[0], satARes[0]);
    }
    if (corte.ncam > 0) {
        delete[] vkx;
        delete[] vky;
        delete[] vporo;
        delete[] vcompRoc;
    }

    if (dutosMRT.ncamadas > 0) {
        delete[] vncamada;
        delete[] vdrcamada;
        for (int i = 0; i < dutosMRT.ncamadas; i++)
            delete[] vPcamada[i];
        delete[] vPcamada;
        delete[] vsO;
        delete[] vsW;
    }
    pBolha = 1000.;
}

PorosRadSimp &PorosRadSimp::operator=(const PorosRadSimp &vPorosRadSimp) {

    if (this != &vPorosRadSimp && vPorosRadSimp.geom.ncamadas > 0) {
        if (tabp > 0 && npontos > 0) {
            for (int i = 0; i < npontos + 2; i++)
                delete[] zdranP[i];
            delete[] zdranP;
            for (int i = 0; i < npontos + 2; i++)
                delete[] dzdpP[i];
            delete[] dzdpP;
            for (int i = 0; i < npontos + 2; i++)
                delete[] dzdtP[i];
            delete[] dzdtP;
        }

        if (flashCompleto == 1 && tabent.npont > 0) {
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.rholF[j];
            delete[] flash.rholF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.rhogF[j];
            delete[] flash.rhogF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.DrholDpF[j];
            delete[] flash.DrholDpF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.DrhogDpF[j];
            delete[] flash.DrhogDpF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.DrholDtF[j];
            delete[] flash.DrholDtF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.DrhogDtF[j];
            delete[] flash.DrhogDtF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.DrhowDtF[j];
            delete[] flash.DrhowDtF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.RSF[j];
            delete[] flash.RSF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.cplF[j];
            delete[] flash.cplF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.cpgF[j];
            delete[] flash.cpgF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.cpwF[j];
            delete[] flash.cpwF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.HlF[j];
            delete[] flash.HlF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.HgF[j];
            delete[] flash.HgF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.sigOGF[j];
            delete[] flash.sigOGF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.sigWGF[j];
            delete[] flash.sigWGF;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.viscO[j];
            delete[] flash.viscO;
            for (int j = 0; j < tabent.npont + 1; j++)
                delete[] flash.viscG[j];
            delete[] flash.viscG;

            delete[] flash.PBF;
            delete[] flash.TBF;
        }

        if (nvecEmul > 0) {
            delete[] BSWVec;
            delete[] emulVec;
        }
        if (flup.corrOM == 7) {
            if (tabVisc.parserie > 0) {
                delete[] tabVisc.visc;
                delete[] tabVisc.temp;
            }
        }
        if (nsatARes > 0) {
            delete[] satARes;
            delete[] tempoSatARes;
        }
        if (nsatFRes > 0) {
            delete[] satFRes;
            delete[] tempoSatFRes;
        }
        if (nAguaLivreFracPoc > 0) {
            delete[] AguaLivreFracPoc;
            delete[] tempoAguaLivreFracPoc;
        }
        if (nPRes > 0) {
            delete[] pRes;
            delete[] tempoPRes;
        }

        if (nglobal > 0)
            delete[] ncamada;
        if (/*drcamada*/ nglobal > 0)
            delete[] drcamada;
        if (ncel > 0) {
            delete[] celula;
        }

        iniciaVariaveis();
        vg1dSP = vPorosRadSimp.vg1dSP;
        lerDados(vPorosRadSimp.entrada);
        double *vkx = 0;
        double *vky = 0;
        double *vporo = 0;
        double *vcompRoc = 0;
        if (corte.ncam > 0) {
            int cam = corte.ncam;
            vkx = new double[cam];
            for (int j = 0; j < cam; j++)
                vkx[j] = mat[corte.indmat[j]].kX;
            vky = new double[cam];
            for (int j = 0; j < cam; j++)
                vky[j] = mat[corte.indmat[j]].kX;
            vporo = new double[cam];
            for (int j = 0; j < cam; j++)
                vporo[j] = mat[corte.indmat[j]].poro;
            vcompRoc = new double[cam];
            for (int j = 0; j < cam; j++)
                vcompRoc[j] = mat[corte.indmat[j]].compRoc;
        }

        dutosMRT = DadosGeoPoro(corte.a, corte.b, corte.ncam, vkx, corte.diam, vky, vporo, vcompRoc);
        int *vncamada = 0;
        double *vdrcamada = 0;
        double **vPcamada = 0;
        double **vsO = 0;
        double **vsW = 0;
        if (dutosMRT.ncamadas > 0) {
            vncamada = new int[dutosMRT.ncamadas];
            for (int i = 0; i < dutosMRT.ncamadas; i++)
                vncamada[i] = corte.discre[i];
            vdrcamada = new double[dutosMRT.ncamadas];
            for (int i = 0; i < dutosMRT.ncamadas; i++) {
                if (i > 0)
                    vdrcamada[i] = 0.5 * (dutosMRT.diamC[i] - dutosMRT.diamC[i - 1]) / vncamada[i];
                else
                    vdrcamada[0] = 0.5 * (dutosMRT.diamC[0] - dutosMRT.a) / vncamada[0];
            }
            vPcamada = new double *[dutosMRT.ncamadas];
            for (int i = 0; i < dutosMRT.ncamadas; i++) {
                vPcamada[i] = new double[vncamada[i] + 1];
            }

            for (int i = 0; i < dutosMRT.ncamadas; i++) {
                for (int j = 0; j <= vncamada[i]; j++)
                    vPcamada[i][j] = pRes[0];
            }
            vsO = new double *[dutosMRT.ncamadas];
            for (int i = 0; i < dutosMRT.ncamadas; i++) {
                vsO[i] = new double[vncamada[i] + 1];
            }

            for (int i = 0; i < dutosMRT.ncamadas; i++) {
                for (int j = 0; j <= vncamada[i]; j++)
                    vsO[i][j] = satFRes[0];
            }
            vsW = new double *[dutosMRT.ncamadas];
            for (int i = 0; i < dutosMRT.ncamadas; i++) {
                vsW[i] = new double[vncamada[i] + 1];
            }

            for (int i = 0; i < dutosMRT.ncamadas; i++) {
                for (int j = 0; j <= vncamada[i]; j++)
                    vsW[i][j] = satARes[0];
            }
        }

        int perm = -1;
        pInt = pW.val[0];

        geom = dutosMRT;
        permanente = perm;
        lenth = geom.ncamadas;
        he = 0.;
        hi = 0.;

        fluxIni = 0.;
        fluxFim = 0.;
        fluxIniA = 0.;
        fluxFimA = 0.;
        fluxIniG = 0.;
        fluxFimG = 0.;
        resGlob = 0.;
        resFim = 0.000001;

        condiTparede = 0;

        zD0 = corte.zDatum0 - zDatumRef;
        zD1 = corte.zDatum1 - zDatumRef;

        dh = espessuraRes;
        dtL = 0.;

        sFRes = satFRes[0];
        sWRes = satARes[0];
        sWPoc = AguaLivreFracPoc[0];

        satConata = satAconat;
        ip = ippoco;

        AguaLivreFrac = 0;

        if (lenth > 0) {
            ncamada = new int[lenth];
            for (int i = 0; i < lenth; i++)
                ncamada[i] = vncamada[i];
            drcamada = new double[lenth];
            for (int i = 0; i < lenth; i++)
                drcamada[i] = vdrcamada[i];

            ncel = 1;
            for (int icam = 0; icam < geom.ncamadas; icam++) {
                for (int idisc = 1; idisc <= ncamada[icam]; idisc++) {
                    ncel++;
                }
            }

            nglobal = 1;
            for (int i = 0; i < geom.ncamadas; i++)
                nglobal += ncamada[i];

            Pint = pW.val[0];
            presRes = pRes[0];
            presRes2 = pRes2;
            dt = temp.dtmax[0];

            geraCel(vPcamada, vsO, vsW, satFRes[0], satARes[0]);
        }
        if (corte.ncam > 0) {
            delete[] vkx;
            delete[] vky;
            delete[] vporo;
            delete[] vcompRoc;
        }

        if (dutosMRT.ncamadas > 0) {
            delete[] vncamada;
            delete[] vdrcamada;
            for (int i = 0; i < dutosMRT.ncamadas; i++)
                delete[] vPcamada[i];
            delete[] vPcamada;
            delete[] vsO;
            delete[] vsW;
        }
    }
    return *this;
}

void PorosRadSimp::iniciaVariaveis() {
    satConata = 0;
    ip = 0;
    ipInj=0.;
    ipProd=0.;
    condiTparede = 0;
    condLoc = 0;
    tabp = 0;
    resFim = 0;
    sWRes = 0;
    sWPoc = 0;
    pRes2 = 0;
    condGlob = 0;
    he = 0;
    hi = 0;
    permanente = 0;
    zD0 = 0;
    zDatumRef = 0;
    espessuraRes = 0;
    dtL = 0;
    pInt = 0;
    ippoco = 0;
    zD1 = 0;
    qTotal = 0;
    satAconat = 0;
    sFRes = 0;
    dh = 0;

    lenth = 0;
    ncamada = 0;
    drcamada = 0;
    Pint = 0;
    presRes = 0;
    presRes2 = 0;
    tRes = 0;
    dt = 0;
    nglobal = 0;

    fluxIni = 0.;
    fluxFim = 0.;
    fluxIniA = 0.;
    fluxFimA = 0.;
    fluxIniG = 0.;
    fluxFimG = 0.;
    resGlob = 0.;
    celula = 0;

    mat = 0;
    nmaterialPoroso = 0;
    pRes = 0;
    tempoPRes = 0;
    nPRes = 0;

    npontos = 0;
    zdranP = 0;
    dzdpP = 0;
    dzdtP = 0;
    nvecEmul = 0;
    BSWVec = 0;
    emulVec = 0;
    corrDeng = 0;

    satARes = 0;
    satFRes = 0;
    AguaLivreFracPoc = 0;
    tempoSatARes = 0;
    tempoSatFRes = 0;
    tempoAguaLivreFracPoc = 0;

    nsatARes = 0;
    nsatFRes = 0;
    nAguaLivreFracPoc = 0;

    reinicia = 0;
    erroPermanente = 1000.;
    acessorio = 1;

    DfluxIni = 0.;
    DfluxIniG = 0.;
    DfluxIniA = 0.;

    kontaTempoImp = 0;

    posicMarlim = 0;

    kontaRenovaComp = 0;
    tipoTabelaDinamica = 0;

    celula = 0;
    ncel = 0;
    nPRes = 0;

    geom = DadosGeoPoro();
    fluc = ProFluCol();
    flup = ProFlu();

    dutosMRT = DadosGeoPoro();
    corte = cortePoroso();
    pW = detDiriPoroso();
    temp = detTempoPoroso();

    kRelFA = tabelaPemRelOA();
    kRelFG = tabelaPemRelOG();
    pcFA = tabelaPresCapOA();
    pcGF = tabelaPresCapGO();

    ntabDin = 0;
    tipoTabelaDinamica = 0;
    kontaRenovaComp = 0;
    posicMarlim = 0;
    miniTabDt = 0;
    miniTabDp = 0;
    miniTabAtraso = 0;

    flash.rholF = 0;
    flash.rhogF = 0;
    flash.DrholDpF = 0;
    flash.DrhogDpF = 0;
    flash.DrholDtF = 0;
    flash.DrhogDtF = 0;
    flash.DrhowDtF = 0;
    flash.RSF = 0;
    flash.cplF = 0;
    flash.cpgF = 0;
    flash.cpwF = 0;
    flash.HlF = 0;
    flash.HgF = 0;
    flash.sigOGF = 0;
    flash.sigWGF = 0;
    flash.viscO = 0;
    flash.viscG = 0;
    flash.PBF = 0;
    flash.TBF = 0;

    pInt0 = pInt;

    flashCompleto = 0;
    usaTabela = 0;

    temp.parserie = 0;
    temp.parserieImp = 0;
    corte.ncam = 0;

    AguaLivreFrac = 0;
    pBolha = 1000.;
    tipoModelOleo = 1;
    compOleo = 1e-5;
    rhoRef = 900;

    vg1dSP = 0;
}

void PorosRadSimp::lerDados(string nomeArquivoEntrada) {

    entrada = resolveArquivoEntrada(nomeArquivoEntrada);
    FILE *fp = fopen(entrada.c_str(), "r");
    if (!fp)
        logger.log_write_logs_and_exit(LOGGER_FALHA, LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                                       "Arquivo nao encontrado", entrada, "leitura de json");
    char readBuffer[125536];
    FileReadStream is(fp, readBuffer, sizeof(readBuffer));
    Document elementoRaiz;
    elementoRaiz.ParseStream(is);
    fclose(fp);

    assert(elementoRaiz.HasMember("tempo"));

    if (elementoRaiz.HasMember("tempo")) {
        parse_tempo(elementoRaiz["tempo"]);
    } else {
        exit(-1);
    }

    parse_materiais(elementoRaiz["material"]);

    parse_kRelFA(elementoRaiz["kRelFA"]);
    parse_kRelFG(elementoRaiz["kRelFG"]);
    parse_pcFGA(elementoRaiz["pCapi"]);

    if (elementoRaiz.HasMember("fluidoComplementar"))
        parse_fluido_complementar(elementoRaiz["fluidoComplementar"]);
    else {
        int tipoflup = 0;
        double masesp = 0.;
        double compP = 0.;
        double compT = 0.;
        double tensup = 0.;
        double calesp = 0.;
        double condut = 0.;
        double templ = 0.;
        double lvisl = 0.;
        double temph = 0.;
        double lvish = 0.;
        double sal = 0.;
        fluc = ProFluCol(masesp, compP, compT, tensup, calesp,
                         condut, sal, templ, lvisl, temph, lvish, 0, tipoflup);
        fluc.npontos = 0;
    }
    if (tabp > 0) {
        // realizar o parse da chave tabela
        parse_tabela(elementoRaiz["tabelaZ"]);
        zdranP = new double *[npontos + 2];
        for (int i = 0; i < npontos + 2; i++)
            zdranP[i] = new double[npontos + 2];
        dzdpP = new double *[npontos + 2];
        for (int i = 0; i < npontos + 2; i++)
            dzdpP[i] = new double[npontos + 2];
        dzdtP = new double *[npontos + 2];
        for (int i = 0; i < npontos + 2; i++)
            dzdtP[i] = new double[npontos + 2];
    }
    parse_fluido_producao(elementoRaiz["fluidosProducao"]);
    pBolha = flup.PB(1., tRes) / (0.9678411 * 14.69595);

    if (tabp > 0) {
        double TCMin = 0;
        double TCMax = 0;
        double PCMin = 0;
        double PCMax = 0;
        if (corrDeng == 0) {
            TCMin = flup.TC;
            TCMax = flup.TC;
            PCMin = flup.PC;
            PCMax = flup.PC;
        } else {
            double PC = 708.75 - 57.5 * 0.5538;
            double TC = 169 + 314.0 * 0.5538;
            TCMin = TC;
            TCMax = TC;
            PCMin = PC;
            PCMax = PC;
        }
        if (flup.TC < TCMin)
            TCMin = flup.TC;
        if (flup.TC > TCMax)
            TCMax = flup.TC;
        if (flup.PC < PCMin)
            PCMin = flup.PC;
        if (flup.PC > PCMax)
            PCMax = flup.PC;
        tabentCrit.npont = tabent.npont;
        tabentCrit.tmin = (tabent.tmin + units::kZeroCelsiusInKelvin) / ((TCMax - 460. - 32.) / 1.8 + units::kZeroCelsiusInKelvin);
        tabentCrit.tmax = (tabent.tmax + units::kZeroCelsiusInKelvin) / ((TCMin - 460. - 32.) / 1.8 + units::kZeroCelsiusInKelvin);
        tabentCrit.pmin = tabent.pmin * 0.9678411 * 14.69595 / PCMax;
        tabentCrit.pmax = tabent.pmax * 0.9678411 * 14.69595 / PCMin;

        flup.tabela(tabentCrit.pmax, tabentCrit.tmax, tabentCrit.pmin,
                    tabentCrit.tmin);
        flup.tabelaDZDP(tabentCrit.pmax, tabentCrit.tmax,
                        tabentCrit.pmin, tabentCrit.tmin);
        flup.tabelaDZDT(tabentCrit.pmax, tabentCrit.tmax,
                        tabentCrit.pmin, tabentCrit.tmin);
    }

    if (tipoTabelaDinamica == 1) {
        int minNPontos = 0;
        ntabDin = 1;
        tabelaDinamica temp;
        temp.npontosP = minNPontos;
        temp.npontosT = minNPontos;
        temp.celIni = 0;
        temp.celFim = ncel - 1;
        temp.rhogF = 0;
        temp.rholF = 0;
        temp.DrhogDpF = 0;
        temp.DrhogDtF = 0;
        temp.DrholDpF = 0;
        temp.DrholDtF = 0;
        temp.valBO = 0;
        temp.HgF = 0;
        temp.HlF = 0;
        temp.cpgF = 0;
        temp.cplF = 0;
        temp.valZ = 0;
        temp.valdZdT = 0;
        temp.valdZdP = 0;
        temp.tit = 0;
        temp.rs = 0;
        temp.viscG = 0;
        temp.viscO = 0;
        temp.TBF = 0;
        temp.PBF = 0;
        tabDin.push_back(temp);
    }

    if (tipoModelOleo == 0) {
        rhoRef = flup.MasEspoleo(pRes2, tRes);
        double dpPres = 0.01 * pRes2;
        compOleo = (1 / rhoRef) * (flup.MasEspoleo(pRes2 + dpPres, tRes) - rhoRef) / dpPres;
    }

    parse_corte(elementoRaiz["secaoTransversal"]);
    if (elementoRaiz.HasMember("pW")) {
        parse_PW(elementoRaiz["pW"]);
    } else {
        pW.nserie = 1;
        pW.tempo = 0;
        pW.val = 0;
        pW.valSat = 0;
        pW.tempo = new double[pW.nserie];
        pW.val = new double[pW.nserie];
        pW.valSat = new double[pW.nserie];
    }
}

void PorosRadSimp::parse_tempo(Value &tempo_json) {
    string chaveJson("#/tempo");

    temp.perm = 1;
    temp.trans = 0;
    temp.relax = 1.;
    temp.parserie = 0;
    temp.dtmax = 0;
    temp.tempo = 0;
    temp.tmax = 0.;
    temp.tempoImp = 0;
    temp.parserieImp = 0;
    zDatumRef = 0.;
    flashCompleto = 0;
    tabp = 0;
    miniTabAtraso = 10;
    miniTabDp = 10.;
    miniTabDt = 10.;
    satAconat = 0.;
    ippoco = 1.;

    tipoModelOleo = 1;
    compOleo = 1e-5;
    rhoRef = 900;

    if (tempo_json.HasMember("modeloFluido"))
        tipoModelOleo =
            tempo_json["modeloFluido"].GetInt();

    if (tempo_json.HasMember("modeloFluidoTabelaFlash"))
        flashCompleto =
            tempo_json["modeloFluidoTabelaFlash"].GetBool();
    // caso simulacao com tabela flash - modeloFluidoTabelaFlash: true
    if (flashCompleto == 0) {
        int verifComp = 0;
        if (tempo_json.HasMember("modeloFluidoComposicional"))
            verifComp = tempo_json["modeloFluidoComposicional"].GetBool();
        flashCompleto += 2 * verifComp;
    }
    if (flashCompleto == 0) {
        if (tempo_json.HasMember("tabP"))
            tabp = tempo_json["tabP"].GetInt();
        if (tempo_json.HasMember("correcaoDenGasLivreBlackOil"))
            corrDeng = tempo_json["correcaoDenGasLivreBlackOil"].GetInt();
    }
    if (flashCompleto == 2) {
        if (tempo_json.HasMember("miniTabDinAtraso"))
            miniTabAtraso = tempo_json["miniTabDinAtraso"].GetInt();
        if (tempo_json.HasMember("miniTabDinDp"))
            miniTabDp = tempo_json["miniTabDinDp"].GetInt();
        if (tempo_json.HasMember("miniTabDinDt"))
            miniTabDt = tempo_json["miniTabDinDt"].GetInt();
    }
    if (flashCompleto == 1 || flashCompleto == 2) {
        if (tempo_json.HasMember("pvtsimArq"))
            pvtsimarq = pathArqExtEntrada + string(tempo_json["pvtsimArq"].GetString());
        else {
            logger.log(LOGGER_FALHA,
                       LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                       "Chaves 'pvtsimArq' inexistente",
                       chaveJson, "Condicoes de tempo");
        }
    }
    if (flashCompleto == 2) {
        if (tempo_json.HasMember("modeloTabelaDinamica"))
            tipoTabelaDinamica = tempo_json["modeloTabelaDinamica"].GetInt();
        else
            tipoTabelaDinamica = 0;
    }

    satAconat = tempo_json["aguaConata"].GetDouble();
    ippoco = tempo_json["ipLocal"].GetDouble();
    ipProd=ippoco;
    ipInj=0.;
    tRes = tempo_json["temperaturaReservatorio"].GetDouble();
    espessuraRes = tempo_json["espessuraReservatorio"].GetDouble();

    zDatumRef = tempo_json["datumReferencia"].GetDouble();

    pRes2 = tempo_json["pressaoReferencia"].GetDouble();

    if (tempo_json.HasMember("tmax"))
        temp.tmax =
            tempo_json["tmax"].GetDouble();
    if (tempo_json.HasMember("perm"))
        temp.perm =
            tempo_json["perm"].GetBool();
    if (tempo_json.HasMember("trans"))
        temp.trans =
            tempo_json["trans"].GetBool();
    if (tempo_json.HasMember("relax"))
        temp.relax =
            tempo_json["relax"].GetDouble();

    if (tempo_json.HasMember("dtMax"))
        temp.parserie =
            tempo_json["dtMax"].Size();
    else if (temp.trans == 1)
        logger.log(LOGGER_FALHA,
                   LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                   "Chave 'dtMax' inexistente", chaveJson, "condicao de tempo");
    if (tempo_json["dtMax"].Size() != tempo_json["tempo"].Size()) {
        logger.log(LOGGER_FALHA,
                   LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                   "Chaves 'dtMax', 'tempo' com dimensoes diferentes",
                   chaveJson, "Condicoes de tempo");
    }
    temp.dtmax = new double[temp.parserie];
    temp.tempo = new double[temp.parserie];
    for (int i = 0; i < temp.parserie; i++) {
        temp.dtmax[i] = tempo_json["dtMax"][i].GetDouble();
        temp.tempo[i] = tempo_json["tempo"][i].GetDouble();
    }

    if (tempo_json.HasMember("tempoImp"))
        temp.parserieImp =
            tempo_json["tempoImp"].Size();
    else if (temp.trans == 1)
        logger.log(LOGGER_FALHA,
                   LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                   "Chave 'tempoImp' inexistente para impressão do processo transiente", chaveJson, "condicao de tempo");
    temp.tempoImp = new double[temp.parserieImp];
    for (int i = 0; i < temp.parserieImp; i++) {
        temp.tempoImp[i] = tempo_json["tempoImp"][i].GetDouble();
    }

    if (tempo_json.HasMember("tempoSatARes"))
        nsatARes =
            tempo_json["tempoSatARes"].Size();
    else
        logger.log(LOGGER_FALHA,
                   LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                   "Chave 'tempoSatARes' inexistente", chaveJson, "condicao de tempo");
    if (tempo_json["tempoSatARes"].Size() != tempo_json["satARes"].Size()) {
        logger.log(LOGGER_FALHA,
                   LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                   "Chaves 'tempoSatARes', 'satARes' com dimensoes diferentes",
                   chaveJson, "Condicoes de tempo");
    }
    satARes = new double[nsatARes];
    tempoSatARes = new double[nsatARes];
    for (int i = 0; i < nsatARes; i++) {
        satARes[i] = tempo_json["satARes"][i].GetDouble();
        tempoSatARes[i] = tempo_json["tempoSatARes"][i].GetDouble();
    }

    nsatFRes = 1.;
    satFRes = new double[nsatFRes];
    tempoSatFRes = new double[nsatFRes];
    for (int i = 0; i < nsatFRes; i++) {
        satFRes[i] = 1.;
        tempoSatFRes[i] = 0;
    }

    nAguaLivreFracPoc=1;
    AguaLivreFracPoc = new double[nAguaLivreFracPoc];
    tempoAguaLivreFracPoc = new double[nAguaLivreFracPoc];
    for (int i = 0; i < nAguaLivreFracPoc; i++) {
        AguaLivreFracPoc[i] = satAconat;
        tempoAguaLivreFracPoc[i] = 0.;
    }
    /*if (tempo_json.HasMember("tempoAguaLivreFracPoc"))
        nAguaLivreFracPoc =
            tempo_json["tempoAguaLivreFracPoc"].Size();
    else
        nAguaLivreFracPoc = 1;
    if (tempo_json.HasMember("tempoAguaLivreFracPoc")) {
        if (tempo_json["tempoAguaLivreFracPoc"].Size() != tempo_json["AguaLivreFracPoc"].Size()) {
            logger.log(LOGGER_FALHA,
                       LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                       "Chaves 'tempoAguaLivreFracPoc', 'AguaLivreFracPoc' com dimensoes diferentes",
                       chaveJson, "Condicoes de tempo");
        }
        AguaLivreFracPoc = new double[nAguaLivreFracPoc];
        tempoAguaLivreFracPoc = new double[nAguaLivreFracPoc];
        for (int i = 0; i < nAguaLivreFracPoc; i++) {
            AguaLivreFracPoc[i] = tempo_json["AguaLivreFracPoc"][i].GetDouble();
            tempoAguaLivreFracPoc[i] = tempo_json["tempoAguaLivreFracPoc"][i].GetDouble();
        }
    } else {
        AguaLivreFracPoc = new double[nAguaLivreFracPoc];
        tempoAguaLivreFracPoc = new double[nAguaLivreFracPoc];
        for (int i = 0; i < nAguaLivreFracPoc; i++) {
            AguaLivreFracPoc[i] = satAconat;
            tempoAguaLivreFracPoc[i] = 0.;
        }
    }*/

    if (tempo_json.HasMember("pressaoReservatorio"))
        nPRes =
            tempo_json["tempoPReservatorio"].Size();
    else
        nPRes = 1;
    if (tempo_json.HasMember("tempoPReservatorio")) {
        if (tempo_json["tempoPReservatorio"].Size() != tempo_json["pressaoReservatorio"].Size()) {
            logger.log(LOGGER_FALHA,
                       LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                       "Chaves 'tempoPReservatorio', 'pressaoReservatorio' com dimensoes diferentes",
                       chaveJson, "Condicoes de tempo");
        }
        pRes = new double[nPRes];
        tempoPRes = new double[nPRes];
        for (int i = 0; i < nPRes; i++) {
            pRes[i] = tempo_json["pressaoReservatorio"][i].GetDouble();
            tempoPRes[i] = tempo_json["tempoPReservatorio"][i].GetDouble();
        }
    } else {
        pRes = new double[nAguaLivreFracPoc];
        tempoPRes = new double[nAguaLivreFracPoc];
        for (int i = 0; i < nPRes; i++) {
            pRes[i] = pRes2;
            tempoPRes[i] = 0.;
        }
    }
}

void PorosRadSimp::parse_tabela(Value &tabela_json) {
    /*
     * "tabela": { "ativo": false, "nPontos": 21, "pressaoMaxima": 600, "pressaominima": 2, "temperaturaMaxima": 200, "temperaturaMinima": -100 }
     */

    // de-para do elemento "tabela" obtido do json para o struct correspondente
    tabent.npont = tabela_json["nPontos"].GetInt();
    tabent.pmax = tabela_json["pressaoMaxima"].GetDouble();
    tabent.pmin = tabela_json["pressaoMinima"].GetDouble();
    tabent.tmax = tabela_json["temperaturaMaxima"].GetDouble();
    tabent.tmin = tabela_json["temperaturaMinima"].GetDouble();
    npontos = tabent.npont;
}

void PorosRadSimp::parse_corte(Value &corte_json) {
    // de-para do elementoPoisson do json para o struct
    corte.a = corte_json["diametroInterno"].GetDouble();
    corte.b = corte.a;
    corte.ncam = corte_json["camadas"].Size();
    corte.zDatum1 = corte_json["zInterno"].GetDouble();
    corte.zDatum0 = corte_json["zPoco"].GetDouble();
    corte.diam = new double[corte.ncam];
    corte.indmat = new int[corte.ncam];
    corte.discre = new int[corte.ncam];
    // percorrer a lista de camadas da seção transversal
    for (int j = 0; j < corte.ncam; j++) {
        double esp = corte_json["camadas"][j]["espessura"].GetDouble();
        if (j == 0)
            corte.diam[j] = corte.a + 2. * esp;
        else
            corte.diam[j] = corte.diam[j - 1] + 2. * esp;

        corte.discre[j] =
            corte_json["camadas"][j]["discretizacao"].GetInt();
        corte.indmat[j] =
            corte_json["camadas"][j]["idMaterial"].GetInt();
    }
}

void PorosRadSimp::parse_materiais(Value &materialPoroso_json) {
    // obter o tamanho do elementoPoisson do Json
    nmaterialPoroso = materialPoroso_json.Size();
    // caso o tamanho do elementoPoisson seja maior que zero
    if (nmaterialPoroso > 0) {
        // vetor de materiais
        mat = new materialPoroso[nmaterialPoroso];
        // loop para carga do vetor do JSON
        for (int i = 0; i < nmaterialPoroso; i++) {

            mat[i].kX = 0;
            mat[i].kY = 0;
            mat[i].poro = 0;
            mat[i].compRoc = 0;

            mat[i].kX = materialPoroso_json[i]["permeabilidadeY"].GetDouble() * (9.869233 / (1e16));
            mat[i].kY = materialPoroso_json[i]["permeabilidadeY"].GetDouble() * (9.869233 / (1e16));
            mat[i].poro = materialPoroso_json[i]["porosidade"].GetDouble();
            mat[i].compRoc = materialPoroso_json[i]["compressibilidadeRocha"].GetDouble();
        }
    }
}

void PorosRadSimp::parse_kRelFA(Value &kRelFA_json) {
	if(tipoModelOleo!=2){
		kRelFA.npont = kRelFA_json["satA"].Size();
		kRelFA.permRelOW = new double[kRelFA.npont];
		kRelFA.permRelW = new double[kRelFA.npont];
		kRelFA.satW = new double[kRelFA.npont];
		for (int i = 0; i < kRelFA.npont; i++) {
			kRelFA.satW[i] = kRelFA_json["satA"][i].GetDouble();
			kRelFA.permRelW[i] = kRelFA_json["kRelA"][i].GetDouble();
			kRelFA.permRelOW[i] = kRelFA_json["kRelFA"][i].GetDouble();
		}
	}
	else{
		kRelFA.npont = kRelFA_json["satA"].Size();
		kRelFA.permRelOW = new double[kRelFA.npont];
		kRelFA.permRelW = new double[kRelFA.npont];
		kRelFA.satW = new double[kRelFA.npont];
		for (int i = 0; i < kRelFA.npont; i++) {
			kRelFA.satW[i] = kRelFA_json["satA"][i].GetDouble();
			kRelFA.permRelW[i] = kRelFA_json["kRelA"][i].GetDouble();
			kRelFA.permRelOW[i] = 0.;
		}
	}
}

void PorosRadSimp::parse_kRelFG(Value &kRelFG_json) {
	if(tipoModelOleo!=2){
		kRelFG.npont = kRelFG_json["satG"].Size();
		kRelFG.permRelG = new double[kRelFG.npont];
		kRelFG.permRelOG = new double[kRelFG.npont];
		kRelFG.satG = new double[kRelFG.npont];
		for (int i = 0; i < kRelFG.npont; i++) {
			kRelFG.satG[i] = kRelFG_json["satG"][i].GetDouble();
			kRelFG.permRelG[i] = kRelFG_json["kRelG"][i].GetDouble();
    	    kRelFG.permRelOG[i] = kRelFG_json["kRelFG"][i].GetDouble();
		}
	}
	else{
		kRelFG.npont = kRelFG_json["satG"].Size();
		kRelFG.permRelG = new double[kRelFG.npont];
		kRelFG.permRelOG = new double[kRelFG.npont];
		kRelFG.satG = new double[kRelFG.npont];
		for (int i = 0; i < kRelFG.npont; i++) {
			kRelFG.satG[i] = kRelFG_json["satG"][i].GetDouble();
			kRelFG.permRelG[i] = kRelFG_json["kRelG"][i].GetDouble();
    	    kRelFG.permRelOG[i] = 0.;
		}
	}
}

void PorosRadSimp::parse_pcFGA(Value &pCapi_json) {
    // psi
	//if(tipoModelOleo!=2){
		pcFA.npont = pCapi_json["satA"].Size();
		pcFA.satW = new double[pcFA.npont];
		pcFA.presCapOW = new double[pcFA.npont];
		for (int i = 0; i < pcFA.npont; i++) {
			pcFA.satW[i] = pCapi_json["satA"][i].GetDouble();
			pcFA.presCapOW[i] = pCapi_json["pcFA"][i].GetDouble() / (14.69595 * 0.9678411);
		}

		pcGF.npont = 1;
		pcGF.satG = new double[pcGF.npont];
		pcGF.presCapGO = new double[pcGF.npont];
		for (int i = 0; i < pcGF.npont; i++) {
			pcGF.satG[i] = 0.;
			pcGF.presCapGO[i] = 0.;
		}

		pcGA.npont = 1;
		pcGA.satW = new double[pcGA.npont];
		pcGA.presCapGW = new double[pcGA.npont];
		for (int i = 0; i < pcGA.npont; i++) {
			pcGA.satW[i] = 0.;
			pcGA.presCapGW[i] = 0.;
		}
	/*}
	else{
		pcGA.npont = pCapi_json["satA"].Size();
		pcGA.satW = new double[pcGA.npont];
		pcGA.presCapGW = new double[pcGA.npont];
		for (int i = 0; i < pcFA.npont; i++) {
			pcGA.satW[i] = pCapi_json["satA"][i].GetDouble();
			pcGA.presCapGW[i] = pCapi_json["pcGA"][i].GetDouble() / (14.69595 * 0.9678411);
		}

		pcGF.npont = 1;
		pcGF.satG = new double[pcGF.npont];
		pcGF.presCapGO = new double[pcGF.npont];
		for (int i = 0; i < pcGF.npont; i++) {
			pcGF.satG[i] = 0.;
			pcGF.presCapGO[i] = 0.;
		}

		pcFA.npont = 1;
		pcFA.satW = new double[pcFA.npont];
		pcFA.presCapOW = new double[pcFA.npont];
		for (int i = 0; i < pcFA.npont; i++) {
			pcFA.satW[i] = 0.;
			pcFA.presCapOW[i] = 0.;
		}
	}*/
}

void PorosRadSimp::geraTabFlash(int var) {

    string pvtfile;
    pvtfile = pvtsimarq;
    string dadosMR = pvtfile;
    ifstream lendoPVTSim(dadosMR.c_str(), ios_base::in);
    string chave;
    char *tenta;
    double testatok;
    int ndiv = tabent.npont - 1;

    Vcr<double> presPVTSim(ndiv + 1);
    Vcr<double> tempPVTSim(ndiv + 1);

    FullMtx<double> VarTemp(ndiv + 2, ndiv + 2);

    char line[4000];
    lendoPVTSim.get(line, 4000);
    tenta = strtok(line, " ,()=");
    while (tenta != nullptr && strcmp(tenta, "PHASE") != 0) {
        tenta = strtok(NULL, " ,()=");
    }
    tenta = strtok(NULL, " ,()=");
    int lacoleitura = 0;

    int threeOrtwo = 0;
    if (strcmp(tenta, "THREE") == 0) {
        threeOrtwo = 1;
        if (var == 1)
            lacoleitura = 1; // rhog
        else if (var == 2)
            lacoleitura = 2; // rhol
        else if (var == 3)
            lacoleitura = 4; // drhogdp
        else if (var == 4)
            lacoleitura = 5; // drholdp
        else if (var == 5)
            lacoleitura = 7; // dhhogdt
        else if (var == 6)
            lacoleitura = 8; // drholdt
        else if (var == 7)
            lacoleitura = 9; // drhowdt
        else if (var == 8)
            lacoleitura = 10; // RS
        else if (var == 9)
            lacoleitura = 15; // Cpg
        else if (var == 10)
            lacoleitura = 16; // Cpl
        else if (var == 11)
            lacoleitura = 17; // Cpw
        else if (var == 12)
            lacoleitura = 18; // Hg
        else if (var == 13)
            lacoleitura = 19; // Hl
        else if (var == 14)
            lacoleitura = 24; // Sig g-l
        else if (var == 15)
            lacoleitura = 25; // Sig g-w
        else if (var == 16)
            lacoleitura = 13; // visc oleo//alteracao6
        else if (var == 17)
            lacoleitura = 12; // visc gas//alteracao6
    } else {
        if (var == 1)
            lacoleitura = 1; // rhog
        else if (var == 2)
            lacoleitura = 2; // rhol
        else if (var == 3)
            lacoleitura = 3; // drhogdp
        else if (var == 4)
            lacoleitura = 4; // drholdp
        else if (var == 5)
            lacoleitura = 5; // dhhogdt
        else if (var == 6)
            lacoleitura = 6; // drholdt
        else if (var == 8)
            lacoleitura = 7; // RS
        else if (var == 9)
            lacoleitura = 10; // Cpg
        else if (var == 10)
            lacoleitura = 11; // Cpl
        else if (var == 12)
            lacoleitura = 12; // Hg
        else if (var == 13)
            lacoleitura = 13; // Hl
        else if (var == 14)
            lacoleitura = 16; // Sig g-l
        else if (var == 16)
            lacoleitura = 9; // visc oleo//alteracao6
        else if (var == 17)
            lacoleitura = 8; // visc gas//alteracao6
    }

    while (chave != "PRESSURE")
        lendoPVTSim >> chave;
    lendoPVTSim.get(line, 4000);
    tenta = strtok(line, " ,()=");
    presPVTSim[0] = atof(tenta) * 1.01971621e-5;
    for (int kontaPVT = 1; kontaPVT <= ndiv; kontaPVT++) {
        tenta = strtok(NULL, " ,");
        presPVTSim[kontaPVT] = atof(tenta) * 1.01971621e-5;
    }
    while (chave != "TEMPERATURE")
        lendoPVTSim >> chave;
    lendoPVTSim.get(line, 4000);
    tenta = strtok(line, " ,()=");
    tempPVTSim[0] = atof(tenta);
    for (int kontaPVT = 1; kontaPVT <= ndiv; kontaPVT++) {
        tenta = strtok(NULL, " ,");
        tempPVTSim[kontaPVT] = atof(tenta);
    }
    if (var == 1) {
        tabent.pmin = presPVTSim[0];
        tabent.pmax = presPVTSim[ndiv];
        tabent.tmin = tempPVTSim[0];
        tabent.tmax = tempPVTSim[ndiv];
    }

    for (int i = 1; i <= ndiv + 1; i++) {
        VarTemp[i][0] = presPVTSim[i - 1];
        for (int j = 1; j <= ndiv + 1; j++) {
            VarTemp[0][j] = tempPVTSim[j - 1];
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
            VarTemp[i][j] = testatok;

            if (i == ndiv + 1 && j == ndiv + 1)
                break;
            while (chave != "PVTTABLE")
                lendoPVTSim >> chave;
        }
    }
    lendoPVTSim.close();
    for (int i = 0; i < ndiv + 2; i++) {
        for (int j = 0; j < ndiv + 2; j++) {
            if (threeOrtwo == 1) {
                if (var == 1)
                    flash.rhogF[i][j] = VarTemp[i][j]; // rhog
                else if (var == 2)
                    flash.rholF[i][j] = VarTemp[i][j]; // rhol
                else if (var == 3)
                    flash.DrhogDpF[i][j] = VarTemp[i][j]; // drhogdp
                else if (var == 4)
                    flash.DrholDpF[i][j] = VarTemp[i][j]; // drholdp
                else if (var == 5)
                    flash.DrhogDtF[i][j] = VarTemp[i][j]; // dhhogdt
                else if (var == 6)
                    flash.DrholDtF[i][j] = VarTemp[i][j]; // drholdt
                else if (var == 7)
                    flash.DrhowDtF[i][j] = VarTemp[i][j]; // drhowdt
                else if (var == 8)
                    flash.RSF[i][j] = VarTemp[i][j]; // RS
                else if (var == 9)
                    flash.cpgF[i][j] = VarTemp[i][j]; // Cpg
                else if (var == 10)
                    flash.cplF[i][j] = VarTemp[i][j]; // Cpl
                else if (var == 11)
                    flash.cpwF[i][j] = VarTemp[i][j]; // Cpw
                else if (var == 12)
                    flash.HgF[i][j] = VarTemp[i][j]; // Hg
                else if (var == 13)
                    flash.HlF[i][j] = VarTemp[i][j]; // Hl
                else if (var == 14)
                    flash.sigOGF[i][j] = VarTemp[i][j]; // Sig g-l
                else if (var == 15)
                    flash.sigWGF[i][j] = VarTemp[i][j]; // Sig g-w
                else if (var == 16)
                    flash.viscO[i][j] = VarTemp[i][j]; // visc oleo //alteracao6
                else if (var == 17)
                    flash.viscG[i][j] = VarTemp[i][j]; // visc gas //alteracao6

                if (var == 8 && i > 0 && j > 0) {
                    double rhostd = 141.5 * 1000. / (131.5 + flup.API);
                    double rgstd = 1.225 * flup.Deng;
                    flash.RSF[i][j] = (flup.RGO - (rhostd + rgstd * flup.RGO) * flash.RSF[i][j] / rgstd) * 35.31467 / 6.29;
                    if (flash.RSF[i][j] < 0)
                        flash.RSF[i][j] = 0.;
                    // falcatrua-teste de consistencia de RS do PVTSIM
                    VarTemp[i][j] = flash.RSF[i][j] * 6.29 / 35.31467;
                }
                if ((var == 16 || var == 17) && i > 0 && j > 0) {
                    if (var == 16)
                        flash.viscO[i][j] *= 1000.;
                    else
                        flash.viscG[i][j] *= 1000.;
                    VarTemp[i][j] *= 1000.;
                }
            } else {
                if (var == 1)
                    flash.rhogF[i][j] = VarTemp[i][j]; // rhog
                else if (var == 2)
                    flash.rholF[i][j] = VarTemp[i][j]; // rhol
                else if (var == 3)
                    flash.DrhogDpF[i][j] = VarTemp[i][j] /**98066.5*/; // drhogdp
                else if (var == 4)
                    flash.DrholDpF[i][j] = VarTemp[i][j] /**98066.5*/; // drholdp
                else if (var == 5)
                    flash.DrhogDtF[i][j] = VarTemp[i][j]; // dhhogdt
                else if (var == 6)
                    flash.DrholDtF[i][j] = VarTemp[i][j]; // drholdt
                else if (var == 8)
                    flash.RSF[i][j] = VarTemp[i][j]; // RS
                else if (var == 9)
                    flash.cpgF[i][j] = VarTemp[i][j]; // Cpg
                else if (var == 10)
                    flash.cplF[i][j] = VarTemp[i][j]; // Cpl
                else if (var == 12)
                    flash.HgF[i][j] = VarTemp[i][j]; // Hg
                else if (var == 13)
                    flash.HlF[i][j] = VarTemp[i][j]; // Hl
                else if (var == 14)
                    flash.sigOGF[i][j] = VarTemp[i][j]; // Sig g-l
                else if (var == 16)
                    flash.viscO[i][j] = VarTemp[i][j]; // visc oleo //alteracao6
                else if (var == 17)
                    flash.viscG[i][j] = VarTemp[i][j]; // visc gas //alteracao6

                if (var == 8 && i > 0 && j > 0) {
                    double rhostd = 141.5 * 1000. / (131.5 + flup.API);
                    double rgstd = 1.225 * flup.Deng;
                    flash.RSF[i][j] = (flup.RGO - (rhostd + rgstd * flup.RGO) * flash.RSF[i][j] / rgstd) * 35.31467 / 6.29;
                    if (flash.RSF[i][j] < 0)
                        flash.RSF[i][j] = 0.;
                    // falcatrua-teste de consistencia de RS do PVTSIM
                    VarTemp[i][j] = flash.RSF[i][j] * 6.29 / 35.31467;
                }
                if ((var == 16 || var == 17) && i > 0 && j > 0) {
                    if (var == 16)
                        flash.viscO[i][j] *= 1000.;
                    else
                        flash.viscG[i][j] *= 1000.;
                    VarTemp[i][j] *= 1000.;
                }
            }
        }
    }

    string variavel;
    if (var == 1)
        variavel = "rhog";
    else if (var == 2)
        variavel = "rhol";
    else if (var == 3)
        variavel = "drhogdp";
    else if (var == 4)
        variavel = "drholdp";
    else if (var == 5)
        variavel = "dhhogdt";
    else if (var == 6)
        variavel = "drholdt";
    else if (var == 7)
        variavel = "drhowdt";
    else if (var == 8)
        variavel = "RS";
    else if (var == 9)
        variavel = "Cpg";
    else if (var == 10)
        variavel = "Cpl";
    else if (var == 11)
        variavel = "Cpw";
    else if (var == 12)
        variavel = "Hg";
    else if (var == 13)
        variavel = "Hl";
    else if (var == 14)
        variavel = "Sig-g-l";
    else if (var == 15)
        variavel = "Sig-g-w";
    else if (var == 16)
        variavel = "visc oleo";
    else if (var == 17)
        variavel = "visc gas";
    ostringstream saidaLatente;
    saidaLatente << pathPrefixoArqSaida << "perfiFlash-" << "-var-"
                 << variavel << ".dat";
    string tmp = saidaLatente.str();
    ofstream escreveMass(tmp.c_str(), ios_base::out);
    escreveMass << VarTemp;
    escreveMass.close();
}

void PorosRadSimp::parse_fluido_producao(
    Value &fluidos_producao_json) {
    // criar variavel para o nome da propriedade json em processo de parse
    string chaveJson("#/fluidosProducao");

    double api = 20;
    double rgo = 0;
    double deng = 1;
    double bsw = 0;
    double denag = 1;
    double templ = 10;
    double lvisl = 2;
    double temph = 20;
    double lvish = 1;
    int tipoemul = 0;
    double bswCorte = 1;
    double yco2 = 0;
    int corrC = 0;
    int corrSat = 0;
    double aemul = 0.;
    double bemul = 0.;
    int vcorrOM = 0;
    int vcorrOV = 0;
    int vcorrOS = 0;
    int corrDeng = 0;
    double PHI100 = 0.765;
    int nvecBSW = 0;

    tabVisc.parserie = 0;
    tabVisc.temp = 0;
    tabVisc.visc = 0;
    if (flashCompleto == 0) {
        // loop para carga do vetor do JSON
        // de-para do elemento "fluidosProducao" do json para o struct
        api = fluidos_producao_json["api"].GetDouble();
        rgo = fluidos_producao_json["rgo"].GetDouble();
        deng =
            fluidos_producao_json["densidadeGas"].GetDouble();
        if (fluidos_producao_json.HasMember("bsw")){
        	bsw = fluidos_producao_json["bsw"].GetDouble();
        	if(bsw>1){
        		logger.log(LOGGER_FALHA,
        				LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
						"BSW > 1", chaveJson,
						"BSW>1");
        	}
        }
        denag = 1;
        if (fluidos_producao_json.HasMember("densidadeAgua"))
            denag =
                fluidos_producao_json["densidadeAgua"].GetDouble();
        if (denag < 1.0)
            denag = 1.0;

        tipoemul = 0;
        if (fluidos_producao_json.HasMember("tipoEmul")) {
            tipoemul =
                fluidos_producao_json["tipoEmul"].GetDouble();
            // caso modelo exponencial
            if (tipoemul == 4) {
                if (!fluidos_producao_json.HasMember("coefAModeloExp") || !fluidos_producao_json.HasMember("coefBModeloExp")) {
                    // RN-041: Chaves "coefAModeloExp", "coefBModeloExp" requeridas em caso de "modeloOleoMorto=0"
                    // incluir falha
                    logger.log(LOGGER_FALHA,
                               LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                               "Chaves 'coefAModeloExp', 'coefBModeloExp' requeridas",
                               chaveJson, "tipoEmul=4");
                } else {
                    aemul =
                        fluidos_producao_json["coefAModeloExp"].GetDouble();
                    bemul =
                        fluidos_producao_json["coefBModeloExp"].GetDouble();
                }
            } else if (tipoemul == 5 && fluidos_producao_json.HasMember("PHI100"))
                PHI100 = fluidos_producao_json["PHI100"].GetDouble();
            else if (tipoemul == 6 && nvecBSW == 0) {
                nvecBSW = 1;
                if (!fluidos_producao_json.HasMember("BSWVec") ||
                    !fluidos_producao_json.HasMember("emulVec")) {
                    logger.log(LOGGER_FALHA,
                               LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                               "Chaves 'BSWVec', 'emulVec' requeridas",
                               chaveJson, "tipoEmul=6");
                } else {
                    nvecEmul = fluidos_producao_json["BSWVec"].Size();
                    if (nvecEmul != fluidos_producao_json["emulVec"].Size()) {
                        logger.log(LOGGER_FALHA,
                                   LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                                   "Chaves 'BSWVec', 'emulVec' com dimensoes diferentes",
                                   chaveJson, "tipoEmul=6");
                    } else {
                        BSWVec = new double[nvecEmul];
                        emulVec = new double[nvecEmul];
                        for (int i = 0; i < nvecEmul; i++) {
                            BSWVec[i] = fluidos_producao_json["AguaLivreFracVec"][i].GetDouble();
                            emulVec[i] = fluidos_producao_json["emulVec"][i].GetDouble();
                        }
                    }
                }
            }
        }
        bswCorte = 1.;
        if (fluidos_producao_json.HasMember("bswCorte"))
            bswCorte =
                fluidos_producao_json["bswCorte"].GetDouble();
        yco2 =
            fluidos_producao_json["fracCO2"].GetDouble();
        corrC =
            fluidos_producao_json["correlacaoCritica"].GetInt();

        if (fluidos_producao_json.HasMember("modeloRsPb")) {
            corrSat =
                fluidos_producao_json["modeloRsPb"].GetInt();
            // caso modelo RsPb da Livia
        }

        vcorrOM = 0;
        // caso modelo oleo morto preenchido
        if (fluidos_producao_json.HasMember("modeloOleoMorto")) {
            // 0->ASTM 1->Beggs&Robinson 2->Beggs & Robinson Modificado 3-> Glaso 4-> Kartoatmodjo_Schmidt 4->Petrosky_Farshad 6->Beal
            vcorrOM =
                fluidos_producao_json["modeloOleoMorto"].GetInt();
        }
        if (vcorrOM == 0) {
            if (!fluidos_producao_json.HasMember("temp1") || !fluidos_producao_json.HasMember("visc1") || !fluidos_producao_json.HasMember("temp2") || !fluidos_producao_json.HasMember("visc2")) {
                // RN-031: Chaves "temp1", "visc1", "temp2", "visc2" requeridas em caso de "modeloOleoMorto=0"
                // incluir falha
                logger.log(LOGGER_FALHA,
                           LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                           "Chaves 'temp1', 'visc1', 'temp2', 'visc2' requeridas",
                           chaveJson,
                           "modeloOleoMorto = 0 ou ausente");
            } else {
                templ =
                    fluidos_producao_json["temp1"].GetDouble();
                lvisl =
                    fluidos_producao_json["visc1"].GetDouble();
                temph =
                    fluidos_producao_json["temp2"].GetDouble();
                lvish =
                    fluidos_producao_json["visc2"].GetDouble();
            }
        } else if (vcorrOM == 7) {
            if (!fluidos_producao_json.HasMember("tempOleoMorto") || !fluidos_producao_json.HasMember("viscOleoMorto")) {
                logger.log(LOGGER_FALHA,
                           LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                           "Chaves 'tempOleoMorto', 'viscOleoMorto' requeridas",
                           chaveJson,
                           "modeloOleoMorto = 7 ou ausente");
            } else {
                tabVisc.parserie = fluidos_producao_json["tempOleoMorto"].Size();
                tabVisc.temp = new double[tabVisc.parserie];
                tabVisc.visc = new double[tabVisc.parserie];
                for (int itab = 0; itab < tabVisc.parserie; itab++) {
                    tabVisc.temp[itab] = fluidos_producao_json["tempOleoMorto"][itab].GetDouble();
                    tabVisc.visc[itab] = fluidos_producao_json["viscOleoMorto"][itab].GetDouble();
                }
            }
        }

        // caso modelo oleo vivo preenchido
        if (fluidos_producao_json.HasMember("modeloOleoVivo"))
            // 0->Beggs_Robinson 1->Kartoatmodjo_Schmidt 2->Petrosky_Farshad
            vcorrOV =
                fluidos_producao_json["modeloOleoVivo"].GetInt();

        // caso modelo oleo subsaturado preenchido
        if (fluidos_producao_json.HasMember("modeloOleoSubSaturado"))
            // 0->VAZQUEZ E BEGGS 1->Kartoatmodjo_Schmidt 2->Petrosky_Farshad 3-> Beal 4-> Khan
            vcorrOS =
                fluidos_producao_json["modeloOleoSubSaturado"].GetInt();

        if (fluidos_producao_json.HasMember("correcaoDenGas"))
            corrDeng =
                fluidos_producao_json["correcaoDenGas"].GetInt();

        flup = ProFlu(vg1dSP, api, rgo, deng, bsw,
                      denag, templ, lvisl, temph, lvish, tipoemul, aemul,
                      bemul, PHI100, bswCorte, tabp, yco2, corrC, corrSat,
                      vcorrOM, vcorrOV, vcorrOS, flashCompleto, 0);
        flup.zdranP = zdranP;
        flup.dzdpP = dzdpP;
        flup.dzdtP = dzdtP;
        flup.npontos = npontos;
        flup.viscBlackOil = 1;
        flup.modelaAgua = 1;
        flup.corrDeng = corrDeng;
        flup.nvecEmul = nvecEmul;
        flup.BSWVec = BSWVec;
        flup.emulVec = emulVec;
        flup.dStockTankVaporMassFraction = flup.FracMass(1.01, 20.);
        flup.parserie = tabVisc.parserie;
        flup.viscTab = tabVisc.visc;
        flup.tempTab = tabVisc.temp;
    } else if (flashCompleto == 1) {

        /*if (fluidos_producao_json.HasMember("pvtsimArq"))
            pvtsimarq = pathArqExtEntrada + string(fluidos_producao_json["pvtsimArq"].GetString());

        string dadosMRPre;
        dadosMRPre = pvtsimarq;
        ifstream lendoPVTSimPre(dadosMRPre.c_str(), ios_base::in);
        string chave;
        char *tenta;
        double testatok;
        char line[4000];
        lendoPVTSimPre.get(line, 4000);
        tenta = strtok(line, " ,()=");
        lendoPVTSimPre >> chave;
        while (chave != "BUBBLEPRESSURES") {
            lendoPVTSimPre >> chave;
        }

        lendoPVTSimPre.get(line, 4000);
        int ntab = 0;
        tenta = strtok(line, " ,()=");
        while (tenta != nullptr && std::string(tenta) != "Pa") {
            ntab++;
            tenta = strtok(NULL, " ,)/");
        }
        lendoPVTSimPre.close();
        tabent.npont = ntab;
        flash.arquivo = pvtsimarq;*/

		string dadosMRPre;
        dadosMRPre = pvtsimarq;
		ifstream lendoPVTSimPre(dadosMRPre.c_str(), ios_base::in);
		string chave;
		char* tenta;
		double testatok;
		char line[50000];

		// LÃª linha com possÃ­vel quebra

		lendoPVTSimPre >> chave;
		while (chave != "PRESSURE") {
			lendoPVTSimPre >> chave;
			if(lendoPVTSimPre.eof( )){
				logger.log_write_logs_and_exit(LOGGER_FALHA,
				LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
						"Arquivo PVTSIM com problemas", chaveJson,
						"pvtsimArq");
				break;
			}
		}


		// LÃª novamente linha com quebra e monta linha unificada
		std::string linha_completa = ler_linha_continua(lendoPVTSimPre);
		strcpy(line, linha_completa.c_str());

		int ntab=0;
		tenta = strtok(line, " ,()=");
		chave=std::string(tenta);
		while(tenta != nullptr && (chave!="Pa" && chave!="PA")){
			ntab++;
			tenta = strtok(NULL, " ,)/");
			chave=std::string(tenta);

			if(lendoPVTSimPre.eof( )){
				logger.log_write_logs_and_exit(LOGGER_FALHA,
				LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
						"Arquivo PVTSIM com problemas", chaveJson,
						"pvtsimArq");
			}

			if(chave=="\r"){
				tenta = strtok(NULL, " ,)/");
				if(lendoPVTSimPre.eof( )){
					logger.log_write_logs_and_exit(LOGGER_FALHA,
					LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
							"Arquivo PVTSIM com problemas", chaveJson,
							"pvtsimArq");
				}
				tenta = strtok(NULL, " ,)/");
				if(lendoPVTSimPre.eof( )){
					logger.log_write_logs_and_exit(LOGGER_FALHA,
					LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
							"Arquivo PVTSIM com problemas", chaveJson,
							"pvtsimArq");
				}
			}
		}
		tabent.npont=ntab;

		tenta = strtok(NULL, " ,()=");
		chave=std::string(tenta);
		ntab=0;
		while(tenta != nullptr && chave!="BUBBLEPRESSURES"){
			tenta = strtok(NULL, " ,)/");
			chave=std::string(tenta);
			if(lendoPVTSimPre.eof( )){
				logger.log_write_logs_and_exit(LOGGER_FALHA,
				LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
						"Arquivo PVTSIM com problemas", chaveJson,
						"pvtsimArq");
				break;
			}
		}


		tenta = strtok(NULL, " ,()/=");
		chave=std::string(tenta);
		while(tenta != nullptr && (chave!="Pa" && chave!="PA")){
			ntab++;
			tenta = strtok(NULL, " ,()/=");
			chave=std::string(tenta);

			if(lendoPVTSimPre.eof( )){
				logger.log_write_logs_and_exit(LOGGER_FALHA,
				LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
						"Arquivo PVTSIM com problemas", chaveJson,
						"pvtsimArq");
			}

			if(chave=="\r"){
				tenta = strtok(NULL, " ,)/");
				if(lendoPVTSimPre.eof( )){
					logger.log_write_logs_and_exit(LOGGER_FALHA,
					LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
							"Arquivo PVTSIM com problemas", chaveJson,
							"pvtsimArq");
				}
				tenta = strtok(NULL, " ,)/");
				if(lendoPVTSimPre.eof( )){
					logger.log_write_logs_and_exit(LOGGER_FALHA,
					LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
							"Arquivo PVTSIM com problemas", chaveJson,
							"pvtsimArq");
				}
			}
		}
		//tabent.npontB=ntab;

		lendoPVTSimPre.close();

        denag = 1;
        if (fluidos_producao_json.HasMember("densidadeAgua"))
        	denag = fluidos_producao_json["densidadeAgua"].GetDouble();
        if (denag < 1.0)
        	denag = 1.0;

        if (fluidos_producao_json.HasMember("bsw")){
        	bsw = fluidos_producao_json["bsw"].GetDouble();
        	if(bsw>1){
        		logger.log(LOGGER_FALHA,
        				LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
						"BSW > 1", chaveJson,
						"BSW>1");
        	}
        }

        int modelagua = 1;
        if (fluidos_producao_json.HasMember("modeloAguaBlackOil"))
            modelagua =
                fluidos_producao_json["modeloAguaBlackOil"].GetInt();

        flash.visc = 0; // modelo viscosidade tabela flash
        if (fluidos_producao_json.HasMember("modeloViscBlackOil"))
            flash.visc =
                fluidos_producao_json["modeloViscBlackOil"].GetInt();
        if (flash.visc == 1) { // modelo viscosidade black oil
            vcorrOM = 0;
            // caso modelo oleo morto preenchido
            if (fluidos_producao_json.HasMember("modeloOleoMorto")) {
                // 0->ASTM 1->Beggs&Robinson 2->Beggs & Robinson Modificado 3-> Glaso 4-> Kartoatmodjo_Schmidt 4->Petrosky_Farshad 6->Beal
                vcorrOM =
                    fluidos_producao_json["modeloOleoMorto"].GetInt();
            }
            if (vcorrOM == 0) {
                if (!fluidos_producao_json.HasMember("temp1") || !fluidos_producao_json.HasMember("visc1") || !fluidos_producao_json.HasMember("temp2") || !fluidos_producao_json.HasMember("visc2")) {
                    // RN-031: Chaves "temp1", "visc1", "temp2", "visc2" requeridas em caso de "modeloOleoMorto=0"
                    // incluir falha
                    logger.log(LOGGER_FALHA,
                               LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                               "Chaves 'temp1', 'visc1', 'temp2', 'visc2' requeridas",
                               chaveJson,
                               "modeloOleoMorto = 0 ou ausente");
                } else {
                    templ =
                        fluidos_producao_json["temp1"].GetDouble();
                    lvisl =
                        fluidos_producao_json["visc1"].GetDouble();
                    temph =
                        fluidos_producao_json["temp2"].GetDouble();
                    lvish =
                        fluidos_producao_json["visc2"].GetDouble();
                }
            }

            if (fluidos_producao_json.HasMember("modeloOleoVivo"))
                // 0->Beggs_Robinson 1->Kartoatmodjo_Schmidt 2->Petrosky_Farshad
                vcorrOV =
                    fluidos_producao_json["modeloOleoVivo"].GetInt();
            if (fluidos_producao_json.HasMember("modeloOleoSubSaturado"))
                // 0->VAZQUEZ E BEGGS 1->Kartoatmodjo_Schmidt 2->Petrosky_Farshad 3-> Beal 4-> Khan
                vcorrOS =
                    fluidos_producao_json["modeloOleoSubSaturado"].GetInt();
        } else {
            vcorrOM = 4;
            vcorrOV = 0;
            vcorrOS = 0;
        }

        tipoemul = 0;
        if (fluidos_producao_json.HasMember("tipoEmul"))
            tipoemul =
                fluidos_producao_json["tipoEmul"].GetInt();
        bswCorte = 1.;
        if (fluidos_producao_json.HasMember("bswCorte"))
            bswCorte =
                fluidos_producao_json["bswCorte"].GetDouble();

        if (tipoemul == 4) {
            if (!fluidos_producao_json.HasMember("coefAModeloExp") || !fluidos_producao_json.HasMember("coefBModeloExp")) {
                // RN-041: Chaves "coefAModeloExp", "coefBModeloExp" requeridas em caso de "modeloOleoMorto=0"
                // incluir falha
                logger.log(LOGGER_FALHA,
                           LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                           "Chaves 'coefAModeloExp', 'coefBModeloExp' requeridas",
                           chaveJson, "tipoEmul=4");
            } else {
                aemul =
                    fluidos_producao_json["coefAModeloExp"].GetDouble();
                bemul =
                    fluidos_producao_json["coefBModeloExp"].GetDouble();
            }
        } else if (tipoemul == 5 && fluidos_producao_json.HasMember("PHI100"))
            PHI100 = fluidos_producao_json["PHI100"].GetDouble();
        else if (tipoemul == 6 && nvecBSW == 0) {
            nvecBSW = 1;
            if (!fluidos_producao_json.HasMember("AguaLivreFracVec") ||
                !fluidos_producao_json.HasMember("emulVec")) {
                logger.log(LOGGER_FALHA,
                           LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                           "Chaves 'AguaLivreFracVec', 'emulVec' requeridas",
                           chaveJson, "tipoEmul=6");
            } else {
                nvecEmul = fluidos_producao_json["AguaLivreFracVec"].Size();
                if (nvecEmul != fluidos_producao_json["emulVec"].Size()) {
                    logger.log(LOGGER_FALHA,
                               LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                               "Chaves 'AguaLivreFracVec', 'emulVec' com dimensoes diferentes",
                               chaveJson, "tipoEmul=6");
                } else {
                    BSWVec = new double[nvecEmul];
                    emulVec = new double[nvecEmul];
                    for (int i = 0; i < nvecEmul; i++) {
                        BSWVec[i] = fluidos_producao_json["BSWVec"][i].GetDouble();
                        emulVec[i] = fluidos_producao_json["emulVec"][i].GetDouble();
                    }
                }
            }
        }

        flash.id = 0;
        flash.rholF = new double *[tabent.npont + 1];
        flash.rhogF = new double *[tabent.npont + 1];
        flash.DrholDpF = new double *[tabent.npont + 1];
        flash.DrhogDpF = new double *[tabent.npont + 1];
        flash.DrholDtF = new double *[tabent.npont + 1];
        flash.DrhogDtF = new double *[tabent.npont + 1];
        flash.DrhowDtF = new double *[tabent.npont + 1];
        flash.RSF = new double *[tabent.npont + 1];
        flash.cplF = new double *[tabent.npont + 1];
        flash.cpgF = new double *[tabent.npont + 1];
        flash.cpwF = new double *[tabent.npont + 1];
        flash.HlF = new double *[tabent.npont + 1];
        flash.HgF = new double *[tabent.npont + 1];
        flash.sigOGF = new double *[tabent.npont + 1];
        flash.sigWGF = new double *[tabent.npont + 1];
        flash.viscO = new double *[tabent.npont + 1];
        flash.viscG = new double *[tabent.npont + 1];
        flash.PBF = new double[tabent.npont];
        flash.TBF = new double[tabent.npont];

        for (int k = 0; k < tabent.npont + 1; k++) {
            flash.rholF[k] = new double[tabent.npont + 1];
            flash.rhogF[k] = new double[tabent.npont + 1];
            flash.DrholDpF[k] =
                new double[tabent.npont + 1];
            flash.DrhogDpF[k] =
                new double[tabent.npont + 1];
            flash.DrholDtF[k] =
                new double[tabent.npont + 1];
            flash.DrhogDtF[k] =
                new double[tabent.npont + 1];
            flash.DrhowDtF[k] =
                new double[tabent.npont + 1];
            flash.RSF[k] = new double[tabent.npont + 1];
            flash.cplF[k] = new double[tabent.npont + 1];
            flash.cpgF[k] = new double[tabent.npont + 1];
            flash.cpwF[k] = new double[tabent.npont + 1];
            flash.HlF[k] = new double[tabent.npont + 1];
            flash.HgF[k] = new double[tabent.npont + 1];
            flash.sigOGF[k] = new double[tabent.npont + 1];
            flash.sigWGF[k] = new double[tabent.npont + 1];
            flash.viscO[k] = new double[tabent.npont + 1];
            flash.viscG[k] = new double[tabent.npont + 1];
        }

        for (int k = 0; k < tabent.npont + 1; k++) {
            for (int j = 0; j < tabent.npont + 1; j++) {
                flash.rholF[k][j] = 0;
                flash.rhogF[k][j] = 0;
                flash.DrholDpF[k][j] = 0;
                flash.DrhogDpF[k][j] = 0;
                flash.DrholDtF[k][j] = 0;
                flash.DrhogDtF[k][j] = 0;
                flash.DrhowDtF[k][j] = 0;
                flash.RSF[k][j] = 0;
                flash.cplF[k][j] = 0;
                flash.cpgF[k][j] = 0;
                flash.cpwF[k][j] = 0;
                flash.HlF[k][j] = 0;
                flash.HgF[k][j] = 0;
                flash.sigOGF[k][j] = 0;
                flash.sigWGF[k][j] = 0;
                flash.viscO[k][j] = 0;
                flash.viscG[k][j] = 0;
            }
        }
        for (int k = 0; k < tabent.npont; k++) {
            flash.PBF[k] = 0;
            flash.TBF[k] = 0;
        }

        string dadosMR;
        dadosMR = pvtsimarq;
        ifstream lendoPVTSim(dadosMR.c_str(), ios_base::in);
        lendoPVTSim.get(line, 4000);
        tenta = strtok(line, " ,()=");
        while (strcmp(tenta, "PHASE") != 0) {
            tenta = strtok(NULL, " ,()=");
        }
        tenta = strtok(NULL, " ,()=");
        int threeOrtwo = 0;
        flash.TwoOrThree = 0;
        if (strcmp(tenta, "THREE") == 0) {
            threeOrtwo = 1;
            flash.TwoOrThree = 1;
        }

        lendoPVTSim >> chave;
        while (chave != "GOR")
            lendoPVTSim >> chave;
        lendoPVTSim >> chave;
        lendoPVTSim >> chave;
        rgo = stof(chave);

        while (chave != "STDGASDENSITY")
            lendoPVTSim >> chave;
        lendoPVTSim >> chave;
        lendoPVTSim >> chave;
        deng = stof(chave);
        deng /= 1.225;

        while (chave != "STDOILDENSITY")
            lendoPVTSim >> chave;
        lendoPVTSim >> chave;
        lendoPVTSim >> chave;
        api = stof(chave);
        api /= 1000.;
        api = 141.5 / api - 131.5;

        flup = ProFlu(vg1dSP, api, rgo, deng, bsw,
                      denag, templ, lvisl, temph, lvish, tipoemul, aemul,
                      bemul, PHI100, bswCorte, tabp, yco2, corrC, corrSat,
                      vcorrOM, vcorrOV, vcorrOS, flashCompleto, 0);
        flup.indiceFlash = 0;
        flup.viscBlackOil = flash.visc;
        flup.modelaAgua = modelagua;

        int ndiv = tabent.npont - 1;
        flup.npontos = tabent.npont;
        lendoPVTSim >> chave;
        int lacoleitura = ndiv;

        while (chave != "BUBBLEPRESSURES") {
            lendoPVTSim >> chave;
        }
        lendoPVTSim.get(line, 4000);
        tenta = strtok(line, " ,()=");
        flash.PBF[0] = atof(tenta) * 0.00014503773800722;
        for (int kontaPVT = 1; kontaPVT <= lacoleitura;
             kontaPVT++) {
            tenta = strtok(NULL, " ,");
            testatok = atof(tenta);
            flash.PBF[kontaPVT] = testatok * 0.00014503773800722;
        }
        while (chave != "BUBBLETEMPERATURES") {
            lendoPVTSim >> chave;
        }
        lendoPVTSim.get(line, 4000);
        tenta = strtok(line, " ,()=");
        flash.TBF[0] = atof(tenta);
        for (int kontaPVT = 1; kontaPVT <= lacoleitura;
             kontaPVT++) {
            tenta = strtok(NULL, " ,");
            testatok = atof(tenta);
            flash.TBF[kontaPVT] = testatok;
        }

        FullMtx<double> BolhaTemp(ndiv + 2, 2);
        for (int k = 0; k <= ndiv; k++) {
            BolhaTemp[k][0] = flash.PBF[k];
            BolhaTemp[k][1] = flash.TBF[k];
        }
        ostringstream saidaBolha;
        saidaBolha << pathPrefixoArqSaida << "perfilBolha.dat";
        string tmp = saidaBolha.str();
        ofstream escreveMass(tmp.c_str(), ios_base::out);
        escreveMass << BolhaTemp;
        escreveMass.close();
        lendoPVTSim.close();

        geraTabFlash(1);
        geraTabFlash(2);
        geraTabFlash(3);
        geraTabFlash(4);
        geraTabFlash(5);
        geraTabFlash(6);
        geraTabFlash(8);
        geraTabFlash(9);
        geraTabFlash(10);
        geraTabFlash(12);
        geraTabFlash(13);
        geraTabFlash(14);
        geraTabFlash(16);
        geraTabFlash(17);
        if (threeOrtwo == 1) {
            geraTabFlash(7);
            geraTabFlash(11);
            geraTabFlash(15);
        }
        flup.rhogF = flash.rhogF;

        int erroP = 0;
        int erroT = 0;
        vector<double> dP;
        vector<double> pchange;
        vector<int> indp;
        int ndp = 0;
        vector<double> dT;
        vector<double> tchange;
        vector<int> indt;
        int ndt = 0;
        double dp0 = 0.;
        double dp1;
        double dt0 = 0.;
        double dt1;

        int imin = 1;
        while (flup.rhogF[imin][0] <= 1.0332274497825)
            imin++;
        flup.indMinEquP = imin + 1;
        int iant = imin + 1;
        flup.pMinEqu = flup.rhogF[imin + 1][0];
        flup.delpTab = flup.rhogF[imin + 2][0] - flup.rhogF[imin + 1][0];
        dp0 = (flup.rhogF[ndiv + 1][0] - flup.rhogF[imin + 1][0]) / (ndiv - imin);
        for (int j = imin + 1; j < ndiv; j++) {
            dp0 = flup.rhogF[j + 1][0] - flup.rhogF[j][0];
            dp1 = flup.rhogF[j + 2][0] - flup.rhogF[j + 1][0];
            if (fabs((dp0 - dp1) / dp0) > 1e-3) {
                ndp++;
                pchange.push_back(flup.rhogF[j + 1][0]);
                indp.push_back(j + 1);
                dP.push_back((flup.rhogF[j + 1][0] - flup.rhogF[iant][0]) / (j + 1 - iant));
                iant = j + 1;
                if (ndp > 3)
                    erroP = 1;
            } else if (j == ndiv - 1 && ndp > 0) {
                ndp++;
                pchange.push_back(flup.rhogF[ndiv + 1][0]);
                indp.push_back(ndiv + 1);
                dP.push_back((flup.rhogF[ndiv + 1][0] - flup.rhogF[iant][0]) / (ndiv + 1 - iant));
                if (ndp > 3)
                    erroP = 1;
            }
        }
        if (ndp == 0) {
            ndp++;
            pchange.push_back(flup.rhogF[ndiv + 1][0]);
            indp.push_back(ndiv + 1);
            dP.push_back((flup.rhogF[ndiv + 1][0] - flup.rhogF[imin + 1][0]) / (ndiv - imin));
        }
        if (erroP == 0) {
            flup.pchange = pchange;
            flup.dpchange = dP;
            flup.ipchange = indp;
        }
        flup.delpTab = ndp;
        flup.erroP = erroP;

        imin = 1;
        while (flup.rhogF[0][imin] <= 16)
            imin++;
        flup.indMinEquT = imin + 1;
        iant = imin + 1;
        flup.tMinEqu = flup.rhogF[0][imin + 1];
        flup.deltTab = flup.rhogF[0][imin + 2] - flup.rhogF[0][imin + 1];
        dt0 = (flup.rhogF[0][ndiv + 1] - flup.rhogF[0][imin + 1]) / (ndiv - imin);
        for (int j = imin + 1; j < ndiv; j++) {
            dt0 = flup.rhogF[0][j + 1] - flup.rhogF[0][j];
            dt1 = flup.rhogF[0][j + 2] - flup.rhogF[0][j + 1];
            if (fabs((dt0 - dt1) / dt0) > 1e-3) {
                ndt++;
                tchange.push_back(flup.rhogF[0][j + 1]);
                indt.push_back(j + 1);
                dT.push_back((flup.rhogF[0][j + 1] - flup.rhogF[0][iant]) / (j + 1 - iant));
                iant = j + 1;
                if (ndt > 3)
                    erroT = 1;
            } else if (j == ndiv - 1 && ndt > 0) {
                ndt++;
                tchange.push_back(flup.rhogF[0][ndiv + 1]);
                indt.push_back(ndiv + 1);
                dT.push_back((flup.rhogF[0][ndiv + 1] - flup.rhogF[0][iant]) / (ndiv + 1 - iant));
                if (ndt > 3)
                    erroT = 1;
            }
        }
        if (ndt == 0) {
            ndt++;
            tchange.push_back(flup.rhogF[0][ndiv + 1]);
            indt.push_back(ndiv + 1);
            dT.push_back((flup.rhogF[0][ndiv + 1] - flup.rhogF[0][imin + 1]) / (ndiv - imin));
        }
        if (erroT == 0) {
            flup.tchange = tchange;
            flup.dtchange = dT;
            flup.itchange = indt;
        }
        flup.deltTab = ndt;
        flup.erroT = erroT;

        flup.rholF = flash.rholF;
        flup.DrhogDpF = flash.DrhogDpF;
        flup.DrholDpF = flash.DrholDpF;
        flup.DrhogDtF = flash.DrhogDtF;
        flup.DrholDtF = flash.DrholDtF;
        flup.DrhowDtF = flash.DrhowDtF;
        flup.RSF = flash.RSF;
        flup.cpgF = flash.cpgF;
        flup.cplF = flash.cplF;
        flup.cpwF = flash.cpwF;
        flup.HgF = flash.HgF;
        flup.HlF = flash.HlF;
        flup.sigOGF = flash.sigOGF;
        flup.sigWGF = flash.sigWGF;
        flup.viscO = flash.viscO;
        flup.viscG = flash.viscG;
        flup.PBPVTSim = flash.PBF;
        flup.TBPVTSim = flash.TBF;

        flup.nvecEmul = nvecEmul;
        flup.BSWVec = BSWVec;
        flup.emulVec = emulVec;
        flup.parserie = tabVisc.parserie;
        flup.viscTab = tabVisc.visc;
        flup.tempTab = tabVisc.temp;

        rgo = fluidos_producao_json["rgo"].GetDouble();
        if (rgo > flup.RGO) {
            flup.RGO = rgo;
            flup.IRGO = flup.RGO * 35.31467 / 6.29;
        }

        if (flash.rhogF[0][1] < 20 && flash.rhogF[1][0] < 1.01)
            flup.dStockTankVaporMassFraction = flup.FracMass(1.01, 20.);
        else
            flup.dStockTankVaporMassFraction = 0.5;
    } else {

        string dadosMRPre;
        dadosMRPre = pvtsimarq;
        int npseudo = 0;
        int erro = 0;
        GetMixtureComponentNumberFromExternalFile(dadosMRPre.c_str(), dadosMRPre.size(), 0,
                                                  &npseudo, &erro);
        if (erro != 0)
            logger.log(LOGGER_FALHA, LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                       "Leitura CTM", chaveJson, "Erro na leitura do CTM");
        double fractemp[npseudo];

        compDet.fracMol = new double[npseudo];
        for (int inpseudo = 0; inpseudo < npseudo; inpseudo++)
            compDet.fracMol[inpseudo] = 0.;
        compDet.TIndepPeneloux = new double[npseudo];
        for (int inpseudo = 0; inpseudo < npseudo; inpseudo++)
            compDet.TIndepPeneloux[inpseudo] = 0.;
        compDet.fatAcent = new double[npseudo];
        for (int inpseudo = 0; inpseudo < npseudo; inpseudo++)
            compDet.fatAcent[inpseudo] = 0.;
        compDet.masMol = new double[npseudo];
        for (int inpseudo = 0; inpseudo < npseudo; inpseudo++)
            compDet.masMol[inpseudo] = 0.;
        compDet.parac = new double[npseudo];
        for (int inpseudo = 0; inpseudo < npseudo; inpseudo++)
            compDet.parac[inpseudo] = 0.;
        compDet.presCrit = new double[npseudo];
        for (int inpseudo = 0; inpseudo < npseudo; inpseudo++)
            compDet.presCrit[inpseudo] = 0.;
        compDet.tempCrit = new double[npseudo];
        for (int inpseudo = 0; inpseudo < npseudo; inpseudo++)
            compDet.tempCrit[inpseudo] = 0.;
        compDet.CpIGCoefs = new double[4 * npseudo];
        for (int inpseudo = 0; inpseudo < 4 * npseudo; inpseudo++)
            compDet.CpIGCoefs[inpseudo] = 0.;
        compDet.lij = new double[npseudo * npseudo];
        for (int inpseudo = 0; inpseudo < npseudo * npseudo; inpseudo++)
            compDet.lij[inpseudo] = 0.;
        compDet.kij = new double[npseudo * npseudo];
        for (int inpseudo = 0; inpseudo < npseudo * npseudo; inpseudo++)
            compDet.kij[inpseudo] = 0.;

        InputForViscosity modeloVisc;

        ReadMixtureComponentsFromExternalFile(dadosMRPre.c_str(), dadosMRPre.size(), 0,
                                              &npseudo, &fractemp[0], compDet.masMol,
                                              compDet.tempCrit, compDet.presCrit, compDet.fatAcent,
                                              compDet.parac, compDet.kij, compDet.lij, compDet.TIndepPeneloux,
                                              &compDet.liqModel, compDet.CpIGCoefs, &modeloVisc, &erro);
        int fracusu = 0;
        if (fluidos_producao_json.HasMember("fracMolarUsuario"))
            fracusu = fluidos_producao_json["fracMolarUsuario"].GetDouble();
        if (fracusu == 1) {
            int nusu = fluidos_producao_json["fracMolar"].Size();
            if (nusu != npseudo)
                logger.log(LOGGER_FALHA, LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                           "Dimensao da composicao diferente da dimensao da composicao dada no CTM",
                           chaveJson, "Erro no preenchimento da Fracao Molar");
            for (int j = 0; j < npseudo; j++)
                compDet.fracMol[j] = fluidos_producao_json["fracMolar"][j].GetDouble() / 100.;

        } else
            memcpy(compDet.fracMol, &fractemp[0], npseudo * sizeof(double));
        double totFrac = 0.;
        for (int j = 0; j < npseudo; j++)
            totFrac += compDet.fracMol[j];
        if (totFrac > 1e-15)
            for (int j = 0; j < npseudo; j++)
                compDet.fracMol[j] /= totFrac;
        denag = 1;
        if (fluidos_producao_json.HasMember("densidadeAgua"))
            denag = fluidos_producao_json["densidadeAgua"].GetDouble();
        if (denag < 1.0)
            denag = 1.0;

        if (fluidos_producao_json.HasMember("bsw")){
        	bsw = fluidos_producao_json["bsw"].GetDouble();
        	if(bsw>1){
        		logger.log(LOGGER_FALHA,
        				LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
						"BSW > 1", chaveJson,
						"BSW>1");
        	}
        }

        yco2 =
            fluidos_producao_json["fracCO2"].GetDouble();
        corrC =
            fluidos_producao_json["correlacaoCritica"].GetInt();

        int modelovisc = 1; // modelo viscosidade tabela flash
        if (fluidos_producao_json.HasMember("modeloViscBlackOil"))
            modelovisc =
                fluidos_producao_json["modeloViscBlackOil"].GetInt();
        if (modelovisc == 1) { // modelo viscosidade black oil
            vcorrOM = 0;
            // caso modelo oleo morto preenchido
            if (fluidos_producao_json.HasMember("modeloOleoMorto")) {
                // 0->ASTM 1->Beggs&Robinson 2->Beggs & Robinson Modificado 3-> Glaso 4-> Kartoatmodjo_Schmidt 4->Petrosky_Farshad 6->Beal
                vcorrOM =
                    fluidos_producao_json["modeloOleoMorto"].GetInt();
            }
            if (vcorrOM == 0) {
                if (!fluidos_producao_json.HasMember("temp1") || !fluidos_producao_json.HasMember("visc1") || !fluidos_producao_json.HasMember("temp2") || !fluidos_producao_json.HasMember("visc2")) {
                    // RN-031: Chaves "temp1", "visc1", "temp2", "visc2" requeridas em caso de "modeloOleoMorto=0"
                    // incluir falha
                    logger.log(LOGGER_FALHA,
                               LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                               "Chaves 'temp1', 'visc1', 'temp2', 'visc2' requeridas",
                               chaveJson,
                               "modeloOleoMorto = 0 ou ausente");
                } else {
                    templ =
                        fluidos_producao_json["temp1"].GetDouble();
                    lvisl =
                        fluidos_producao_json["visc1"].GetDouble();
                    temph =
                        fluidos_producao_json["temp2"].GetDouble();
                    lvish =
                        fluidos_producao_json["visc2"].GetDouble();
                }
            }

            if (fluidos_producao_json.HasMember("modeloOleoVivo"))
                // 0->Beggs_Robinson 1->Kartoatmodjo_Schmidt 2->Petrosky_Farshad
                vcorrOV =
                    fluidos_producao_json["modeloOleoVivo"].GetInt();
            if (fluidos_producao_json.HasMember("modeloOleoSubSaturado"))
                // 0->VAZQUEZ E BEGGS 1->Kartoatmodjo_Schmidt 2->Petrosky_Farshad 3-> Beal 4-> Khan
                vcorrOS =
                    fluidos_producao_json["modeloOleoSubSaturado"].GetInt();
        } else {
            vcorrOM = 4;
            vcorrOV = 0;
            vcorrOS = 0;
        }

        tipoemul = 0;
        if (fluidos_producao_json.HasMember("tipoEmul"))
            tipoemul =
                fluidos_producao_json["tipoEmul"].GetInt();
        bswCorte = 1.;
        if (fluidos_producao_json.HasMember("bswCorte"))
            bswCorte =
                fluidos_producao_json["bswCorte"].GetDouble();

        if (tipoemul == 4) {
            if (!fluidos_producao_json.HasMember("coefAModeloExp") || !fluidos_producao_json.HasMember("coefBModeloExp")) {
                // RN-041: Chaves "coefAModeloExp", "coefBModeloExp" requeridas em caso de "modeloOleoMorto=0"
                // incluir falha
                logger.log(LOGGER_FALHA,
                           LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                           "Chaves 'coefAModeloExp', 'coefBModeloExp' requeridas",
                           chaveJson, "tipoEmul=4");
            } else {
                aemul =
                    fluidos_producao_json["coefAModeloExp"].GetDouble();
                bemul =
                    fluidos_producao_json["coefBModeloExp"].GetDouble();
            }
        } else if (tipoemul == 5 && fluidos_producao_json.HasMember("PHI100"))
            PHI100 = fluidos_producao_json["PHI100"].GetDouble();
        else if (tipoemul == 6 && nvecBSW == 0) {
            nvecBSW = 1;
            if (!fluidos_producao_json.HasMember("BSWVec") ||
                !fluidos_producao_json.HasMember("emulVec")) {
                logger.log(LOGGER_FALHA,
                           LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                           "Chaves 'BSWVec', 'emulVec' requeridas",
                           chaveJson, "tipoEmul=6");
            } else {
                nvecEmul = fluidos_producao_json["BSWVec"].Size();
                if (nvecEmul != fluidos_producao_json["emulVec"].Size()) {
                    logger.log(LOGGER_FALHA,
                               LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                               "Chaves 'BSWVec', 'emulVec' com dimensoes diferentes",
                               chaveJson, "tipoEmul=6");
                } else {
                    BSWVec = new double[nvecEmul];
                    emulVec = new double[nvecEmul];
                    for (int i = 0; i < nvecEmul; i++) {
                        BSWVec[i] = fluidos_producao_json["BSWVec"][i].GetDouble();
                        emulVec[i] = fluidos_producao_json["emulVec"][i].GetDouble();
                    }
                }
            }
        }

        flup = ProFlu(vg1dSP, api, rgo, deng, bsw,
                      denag, templ, lvisl, temph, lvish, tipoemul, aemul,
                      bemul, PHI100, bswCorte, tabp, yco2, corrC, corrSat,
                      vcorrOM, vcorrOV, vcorrOS, flashCompleto, 0, npseudo);
        flup.viscBlackOil = modelovisc;
        flup.modelaAgua = 1;
        tabp = 0;
        flup.tabelaDinamica = tipoTabelaDinamica;

        flup.TIndepPeneloux = compDet.TIndepPeneloux;
        flup.fatAcent = compDet.fatAcent;
        flup.masMol = compDet.masMol;
        flup.parac = compDet.parac;
        flup.presCrit = compDet.presCrit;
        flup.tempCrit = compDet.tempCrit;
        flup.CpIGCoefs = compDet.CpIGCoefs;
        flup.lij = compDet.lij;
        flup.kij = compDet.kij;
        flup.liqModel = compDet.liqModel;
        memcpy(flup.fracMol, compDet.fracMol, npseudo * sizeof(double));
        flup.Pmol = 0.;
        for (int j = 0; j < flup.npseudo; j++)
            flup.Pmol += flup.fracMol[j] * flup.masMol[j];
        flup.atualizaPropCompStandard();

        flup.nvecEmul = nvecEmul;
        flup.BSWVec = BSWVec;
        flup.emulVec = emulVec;
        flup.parserie = tabVisc.parserie;
        flup.viscTab = tabVisc.visc;
        flup.tempTab = tabVisc.temp;
    }
}

void PorosRadSimp::parse_fluido_complementar(Value &fluido_json) {
    // caso a propriedade "ativo" esteja habilitada
    // de-para do elementoPoisson "fluido_complementar" do json para o struct fluc
    int tipoflup = 0;
    double masesp = 0.;
    double compP = 0.;
    double compT = 0.;
    double tensup = 0.;
    double calesp = 0.;
    double condut = 0.;
    double templ = 0.;
    double lvisl = 0.;
    double temph = 0.;
    double lvish = 0.;
    double sal = 0.;

    masesp = fluido_json["massaEspecifica"].GetDouble();
    compP = fluido_json["compP"].GetDouble();
    templ = fluido_json["temp1"].GetDouble();
    lvisl = fluido_json["visc1"].GetDouble();
    temph = fluido_json["temp2"].GetDouble();
    lvish = fluido_json["visc2"].GetDouble();

    fluc = ProFluCol(masesp, compP, compT, tensup, calesp,
                     condut, sal, templ, lvisl, temph, lvish, 0, tipoflup);
    fluc.npontos = 0;
}

void PorosRadSimp::parse_PW(Value &pW_json) {
    string chaveJson("#/pW");

    pW.nserie = 1;
    pW.tempo = 0;
    pW.val = 0;
    pW.valSat = 0;

    pW.tempo = new double[pW.nserie];
    pW.val = new double[pW.nserie];
    pW.valSat = new double[pW.nserie];

    /*if (pW_json.HasMember("tempo"))
        pW.nserie =
            pW_json["tempo"].Size();
    else
        logger.log(LOGGER_FALHA,
                   LOG_ERR_PARSE_BUSINESS_RULE_VALIDATION,
                   "Chave 'tempo' inexistente", chaveJson, "pW");

    pW.tempo = new double[pW.nserie];
    pW.val = new double[pW.nserie];
    pW.valSat = new double[pW.nserie];
    for (int i = 0; i < pW.nserie; i++) {
        pW.tempo[i] = pW_json["tempo"][i].GetDouble();
        pW.val[i] = pW_json["valor"][i].GetDouble();
    }*/
}

double PorosRadSimp::interpolaTabela(int nserie, double valx, double *x, double *y) {
    double val;
    int ind = 0;
    double raz;
    for (int i = 0; i <= nserie - 1; i++) {
        if (i < nserie - 1) {
            if (valx >= x[i] && valx < x[i + 1]) {
                ind = i;
                raz = 1 - (valx - x[i]) / (x[i + 1] - x[i]);
                break;
            }
        } else if (i == nserie - 1) {
            ind = i;
            raz = 1;
        }
    }

    double inf = y[ind];
    double sup;
    if (ind < nserie - 1) {
        sup = y[ind + 1];
        val = (inf * raz + (1 - raz) * sup);
    } else
        val = y[ind];

    return val;
}

double PorosRadSimp::fkO(double satW, double satG) {
    double krw = interpolaTabela(kRelFA.npont, satW, kRelFA.satW, kRelFA.permRelW);
    double krow = interpolaTabela(kRelFA.npont, satW, kRelFA.satW, kRelFA.permRelOW);
    double krowC = interpolaTabela(kRelFA.npont, satConata, kRelFA.satW, kRelFA.permRelOW);

    double val = krowC * (((krow / krowC) + krw) - (krw));

    return val;
}

void PorosRadSimp::geraCel(double **const vPcamada, double **const vsF, double **const vsW,
                           const double vsFRes, const double vsWRes) {

    double dzdr = (zD1 - zD0) / (geom.diamC[geom.ncamadas - 1] - geom.a);
    double r0;
    double r1;
    double r2;
    double zdK2;
    double zdK;
    double zdKm;
    double kxl;
    double kxr;
    double kyl;
    double kyr;
    double ql = 0.;
    double qr = 0.;
    double pcamada;
    celula = new celradSimp[ncel];
    int konta = 0;
    r0 = geom.a / 2.;
    r1 = r0;
    r2 = geom.a / 2. + drcamada[0];
    zdK2 = dzdr * (2. * r2 - geom.a) + zD0;
    zdK = dzdr * (2. * r1 - geom.a) + zD0;
    zdKm = dzdr * (2. * r0 - geom.a) + zD0;
    kxl = geom.kX[0];
    kyl = geom.kY[0];
    kxr = geom.kX[0];
    kyr = geom.kY[0];
    pcamada = vPcamada[0][0];
    double sF = vsF[0][0];
    double sW = vsW[0][0];
    tabelaPemRelOA vkRelFA;
    tabelaPemRelOG vkRelFG;
    tabelaPresCapOA vpcFA;
    tabelaPresCapGO vpcGF;
    tabelaPresCapGA vpcGA;
    vkRelFA = kRelFA;
    vkRelFG = kRelFG;
    vpcFA = pcFA;
    vpcGF = pcGF;
    vpcGA = pcGA;
    celula[konta] = celradSimp(vg1dSP, ncel, konta, r0, r2, r1, kxl, kxr,
                               kyl, kyr, geom.poro[0], geom.compRoc[0], pcamada, Pint,
                               presRes2, presRes, ql, qr, tRes, dt, zdKm, zdK, zdK2,
                               dh, sF, sW, sFRes, sWPoc, sWRes,
                               satConata, ip, vkRelFA, vkRelFG, vpcFA, vpcGF,vpcGA, fluc, flup);
    celula[konta].pBolha = pBolha;
    celula[konta].tipoModelOleo = tipoModelOleo;
    celula[konta].compOleo = compOleo;
    celula[konta].rhoRef = rhoRef;
    konta++;
    for (int icam = 0; icam < geom.ncamadas; icam++) {
        for (int idisc = 1; idisc <= ncamada[icam]; idisc++) {
            if (icam > 0 || (icam == 0 && idisc > 0)) {

                if (icam > 0) {
                    r0 = geom.diamC[icam - 1] / 2. + (idisc - 1) * drcamada[icam];
                    r1 = geom.diamC[icam - 1] / 2. + idisc * drcamada[icam];
                    if (idisc < ncamada[icam])
                        r2 = geom.diamC[icam - 1] / 2. + (idisc + 1) * drcamada[icam];
                    else if (icam < geom.ncamadas - 1)
                        r2 = geom.diamC[icam] / 2. + drcamada[icam + 1];
                    else
                        r2 = r1;
                } else {
                    r0 = geom.a / 2. + (idisc - 1) * drcamada[0];
                    r1 = geom.a / 2. + idisc * drcamada[0];
                    if (idisc < ncamada[0])
                        r2 = geom.a / 2. + (idisc + 1) * drcamada[0];
                    else if (icam < geom.ncamadas - 1)
                        r2 = geom.diamC[0] / 2. + drcamada[1];
                    else
                        r2 = r1;
                }
                zdK2 = dzdr * (2. * r2 - geom.a) + zD0;
                zdK = dzdr * (2. * r1 - geom.a) + zD0;
                zdKm = dzdr * (2. * r0 - geom.a) + zD0;
                if (idisc > 0 || icam == 0) {
                    kxl = geom.kX[icam];
                    kyl = geom.kY[icam];
                } else {
                    kxl = geom.kX[icam - 1];
                    kyl = geom.kY[icam - 1];
                }
                if (idisc < ncamada[icam] || icam == geom.ncamadas - 1) {
                    kxr = geom.kX[icam];
                    kyr = geom.kY[icam];
                } else {
                    kxr = geom.kX[icam + 1];
                    kyr = geom.kY[icam + 1];
                }

                pcamada = vPcamada[icam][idisc];
                sF = vsF[icam][idisc];
                sW = vsW[icam][idisc];
                vkRelFA = kRelFA;
                vkRelFG = kRelFG;
                vpcFA = pcFA;
                vpcGF = pcGF;
                vpcGA = pcGA;
                celula[konta] = celradSimp(vg1dSP, ncel, konta, r0, r2, r1, kxl, kxr,
                                           kyl, kyr, geom.poro[icam], geom.compRoc[icam], pcamada, Pint,
                                           presRes2, presRes, ql, qr, tRes, dt, zdKm, zdK, zdK2,
                                           dh, sF, sW, sFRes, sWPoc, sWRes,
                                           satConata, ip, vkRelFA, vkRelFG, vpcFA, vpcGF,vpcGA,
                                           fluc, flup /*,vcelL, vcelR*/);
                celula[konta].pBolha = pBolha;
                celula[konta].tipoModelOleo = tipoModelOleo;
                celula[konta].compOleo = compOleo;
                celula[konta].rhoRef = rhoRef;
                konta++;
            }
        }
    }
    raioFim=r2;
}

double PorosRadSimp::marchaperm(double mastot) {

    double h1;
    double h3;
    hi = h1 = 10000000. * 10000. / geom.a;
    h3 = 50000.;
    he = h3;

    for (int i = ncel - 1; i >= 0; i--) {
        renovaPres(i, mastot);
    }
    return celula[0].Pcamada - celula[0].Pint;
}

double PorosRadSimp::transperm(double mastot) {
    double cal;
    if (mastot < 0) {
        double keq = celula[0].kabsol1;
        double visc = flup.ViscOleo(1., tRes) / 1000.;
        double ip = 98066.52 * (keq / (visc)) /
                    (log(celula[ncel - 1].rm / celula[0].rm) + 0.);
        mastot = ip * (celula[0].presRes - celula[0].Pint) * 1000.;
    }
    double val = marchaperm(mastot);
    double chutePos = 0.;
    double chuteNeg;
    if (val > 0.) {
        chutePos = mastot;
        while (val > 0.) {
            mastot *= 1.1;
            val = marchaperm(mastot);
            if (val > 0.)
                chutePos = mastot;
            else
                chuteNeg = mastot;
        }
    } else {
        chuteNeg = mastot;
        while (val < 0.) {
            mastot *= 0.95;
            val = marchaperm(mastot);
            if (val < 0.)
                chuteNeg = mastot;
            else
                chutePos = mastot;
        }
    }

    cal = zriddr(chutePos, chuteNeg);

    fluxIni = cal;
    fluxFim = cal;

    return cal;
}

void PorosRadSimp::renovaPres(int i, double mTot) {

    if (i == ncel - 1) {
        celula[i].Pcamada = celula[i].presRes;
        celula[i].sF = celula[i].sFRes;
        celula[i].sW = celula[i].sWRes;
    } else {
        double rhomed;
        double rhogmed;
        double rhoamed;
        double miomed;
        double migmed;
        double miamed;
        double dO;
        double dG;
        double dA;
        double grav = 9.82 / 98066.22;

        celula[i + 1].pcFGm = celula[i + 1].interpolaTabela(celula[i + 1].pcGFCel.npont, 1. - celula[i + 1].sF, celula[i + 1].pcGFCel.satG,
                                                            celula[i + 1].pcGFCel.presCapGO);
        celula[i].pcFGm = celula[i].interpolaTabela(celula[i].pcGFCel.npont, 1. - celula[i + 1].sF, celula[i].pcGFCel.satG, celula[i].pcGFCel.presCapGO);
        celula[i + 1].pcAFm = celula[i + 1].interpolaTabela(celula[i + 1].pcFACel.npont, celula[i + 1].sW, celula[i + 1].pcFACel.satW,
                                                            celula[i + 1].pcFACel.presCapOW);
        celula[i].pcAFm = celula[i].interpolaTabela(celula[i].pcFACel.npont, celula[i + 1].sW, celula[i].pcFACel.satW, celula[i].pcFACel.presCapOW);

        rhomed = celula[i + 1].rhoP = celula[i + 1].flup.MasEspoleo(celula[i + 1].Pcamada, tRes);
        rhogmed = celula[i + 1].rhogP = celula[i + 1].flup.MasEspGas(celula[i + 1].Pcamada, tRes);
        rhoamed = celula[i + 1].rhoPa = celula[i + 1].flup.MasEspAgua(celula[i + 1].Pcamada, tRes);

        miomed = celula[i + 1].mif0 = celula[i + 1].flup.ViscOleo(celula[i + 1].Pcamada, tRes) / 1000.;
        migmed = celula[i + 1].mig0 = celula[i + 1].flup.ViscGas(celula[i + 1].Pcamada, tRes) / 1000.;
        miamed = celula[i + 1].mia0 = celula[i + 1].flup.VisAgua(tRes) / 1000.;

        double erro = 10000.;
        celula[i].sF = celula[i + 1].sF;
        celula[i].sW = celula[i + 1].sW;

        while (erro > 1e-5) {
            dO = celula[i + 1].darcyF0 = celula[i + 1].kmed0 * celula[i + 1].kabsol0 * 98066.22 / miomed;
            dG = celula[i + 1].darcyG0 = celula[i + 1].kmedG0 * celula[i + 1].kabsol0 * 98066.22 / migmed;
            dA = celula[i + 1].darcyA0 = celula[i + 1].kmedA0 * celula[i + 1].kabsol0 * 98066.22 / miamed;

            double mTotGeom = mTot * celula[i].drP1 / celula[i].rQcamadaR;
            double termoPR = rhomed * dO + rhogmed * dG + rhoamed * dA;
            double termoGrav = rhomed * dO * (celula[i + 1].zD * rhomed * grav - celula[i + 1].zD0 * rhomed * grav) +
                               rhoamed * dA * (celula[i + 1].zD * rhoamed * grav - celula[i + 1].zD0 * rhoamed * grav) +
                               rhogmed * dG * (celula[i + 1].zD * rhogmed * grav - celula[i + 1].zD0 * rhogmed * grav);
            double termoPresCap = rhogmed * dG * (-celula[i + 1].pcFGm + celula[i].pcFGm) +
                                  rhoamed * dA * (celula[i + 1].pcAFm - celula[i].pcAFm);

            celula[i].Pcamada = celula[i + 1].Pcamada - mTotGeom / termoPR - 1. * termoGrav / termoPR - 1. * termoPresCap / termoPR;
            celula[i + 1].pmed0 = celula[i].pmed1 = 0.5 * (celula[i].Pcamada + celula[i + 1].Pcamada);

            celula[i].rhoP = celula[i].flup.MasEspoleo(celula[i].Pcamada, tRes);
            celula[i].rhogP = celula[i].flup.MasEspGas(celula[i].Pcamada, tRes);
            celula[i].rhoPa = celula[i].flup.MasEspAgua(celula[i].Pcamada, tRes);

            rhomed = celula[i + 1].flup.MasEspoleo(celula[i + 1].pmed0, tRes);
            rhogmed = celula[i + 1].flup.MasEspGas(celula[i + 1].pmed0, tRes);
            rhoamed = celula[i + 1].flup.MasEspAgua(celula[i + 1].pmed0, tRes);
            miomed = celula[i + 1].flup.ViscOleo(celula[i + 1].pmed0, tRes) / 1000.;
            migmed = celula[i + 1].flup.ViscGas(celula[i + 1].pmed0, tRes) / 1000.;
            miamed = celula[i + 1].flup.VisAgua(tRes) / 1000.;

            double vazoleo = dO * (celula[i].rQcamadaR / celula[i].drP1) * (celula[i + 1].Pcamada - celula[i].Pcamada - 1 * rhomed * (celula[i + 1].zD * grav - celula[i + 1].zD0 * grav));
            double vazoleoSTD = vazoleo / celula[i + 1].flup.BOFunc(celula[i].pmed1, tRes);
            double vazgas = dG * (celula[i].rQcamadaR / celula[i].drP1) * (celula[i + 1].Pcamada - celula[i].Pcamada - 1 * rhogmed * (celula[i + 1].zD * grav - celula[i + 1].zD0 * grav - celula[i + 1].pcFGm + celula[i].pcFGm));
            double vazagua = dA * (celula[i].rQcamadaR / celula[i].drP1) * (celula[i + 1].Pcamada - celula[i].Pcamada - 1 * rhoamed * (celula[i + 1].zD * grav - celula[i + 1].zD0 * grav + celula[i + 1].pcAFm - celula[i].pcAFm));
            double rs1 = celula[i].flup.RS(celula[i].pmed1, tRes) * 6.29 / 35.31467;
            double rs0 = celula[i].flup.RS(celula[i].Pcamada, tRes) * 6.29 / 35.31467;
            double maslib = vazoleoSTD * (rs1 - rs0) * celula[i + 1].rhogstd;
            vazoleo = (vazoleo * rhomed - maslib) / celula[i].rhoP;
            vazgas = (vazgas * rhomed + maslib) / celula[i].rhogP;
            vazagua = vazagua * rhoamed / celula[i].rhoPa;

            double sFiter = celula[i].sF;
            double sWiter = celula[i].sW;
            celula[i].sF = 1. - vazgas * (1 - celula[i].satConata) / (vazgas + vazoleo + vazagua);
            if (celula[i].sF > 1. - 1e-15) {
                celula[i].sF = 1.;
                if (vazgas < 0)
                    vazgas = 0.;
            } else if (celula[i].sF < 1e-15)
                celula[i].sF = 0.;
            celula[i].sW = (vazagua + celula[i].satConata * (vazgas + vazoleo)) / (vazgas + vazoleo + vazagua);
            if (celula[i].sW > celula[i].sF - 1e-15)
                celula[i].sW = celula[i].sF;
            else if (celula[i].sW < celula[i].satConata - 1e-15)
                celula[i].sW = celula[i].satConata;

            erro = (fabs(celula[i].sF - sFiter) + fabs(celula[i].sW - sWiter));

            celula[i].pcFGm = celula[i].interpolaTabela(celula[i].pcGFCel.npont, 1. - celula[i].sF, celula[i].pcGFCel.satG,
                                                        celula[i].pcGFCel.presCapGO);
            celula[i].pcAFm = celula[i].interpolaTabela(celula[i].pcFACel.npont, celula[i].sW, celula[i].pcFACel.satW, celula[i].pcFACel.presCapOW);
        }
    }
}

double PorosRadSimp::SIGN(double a, double b) {
    return (b >= 0 ? 1.0 : -1.0) * fabs(a);
}

double PorosRadSimp::zriddr(double x1, double x2) {
    double xacc = 1e-5;
    int maxit = 100;
    double fmin;
    double xmin;
    double fl = marchaperm(x1);
    double fh = marchaperm(x2);
    if (fabs(fh) < fabs(fl)) {
        fmin = fh;
        xmin = x2;
    } else {
        fmin = fl;
        xmin = x1;
    }
    if ((fl > 0.0 && fh < 0.0) || (fl < 0.0 && fh > 0.0)) {
        double xl = x1;
        double xh = x2;
        double ans = -1.e20;
        for (int j = 0; j < maxit; j++) {
            double xm = 0.5 * (xl + xh);
            double fm = marchaperm(xm);
            if (fabs(fm) < fabs(fmin)) {
                fmin = fm;
                xmin = xm;
            }
            double s = sqrt(fm * fm - fl * fh);
            if (s == 0.0) {
                fmin = marchaperm(xmin);
                return xmin;
            }
            double xnew = xm + (xm - xl) * ((fl >= fh ? 1.0 : -1.0) * fm / s);
            if (fabs(xnew - ans) <= xacc) {
                fmin = marchaperm(xmin);
                return xmin;
            }
            ans = xnew;
            double fnew = marchaperm(ans);
            if (fabs(fnew) < fabs(fmin)) {
                fmin = fnew;
                xmin = ans;
            }
            if (fabs(fnew) <= xacc) {
                fmin = marchaperm(xmin);
                return xmin;
            }
            if (SIGN(fm, fnew) != fm) {
                xl = xm;
                fl = fm;
                xh = ans;
                fh = fnew;
            } else if (SIGN(fl, fnew) != fl) {
                xh = ans;
                fh = fnew;
            } else if (SIGN(fh, fnew) != fh) {
                xl = ans;
                fl = fnew;
            } else
                return -1.e10;
            if (fabs(xh - xl) <= xacc) {
                fmin = marchaperm(xmin);
                return xmin;
            }
        }
        return 1.e10;
    } else {
        if (fabs(fl) <= xacc)
            return x1;
        if (fabs(fh) <= xacc)
            return x2;
        return -1e10;
    }
}

void PorosRadSimp::indrazT(int &ind, double &raz) {
    for (int i = 0; i <= temp.parserie - 1; i++) {
        if (i < temp.parserie - 1) {
            if ((*vg1dSP).tempo >= temp.tempo[i] && (*vg1dSP).tempo < temp.tempo[i + 1]) {
                ind = i;
                raz = 1 - ((*vg1dSP).tempo - temp.tempo[i]) / (temp.tempo[i + 1] - temp.tempo[i]);
                break;
            }
        } else if (i == temp.parserie - 1) {
            ind = i;
            raz = 1;
        }
    }
}

void PorosRadSimp::indrazPW(int &ind, double &raz) {
    for (int i = 0; i <= pW.nserie - 1; i++) {
        if (i < pW.nserie - 1) {
            if ((*vg1dSP).tempo >= pW.tempo[i] && (*vg1dSP).tempo < pW.tempo[i + 1]) {
                ind = i;
                raz = 1 - ((*vg1dSP).tempo - pW.tempo[i]) / (pW.tempo[i + 1] - pW.tempo[i]);
                break;
            }
        } else if (i == pW.nserie - 1) {
            ind = i;
            raz = 1;
        }
    }
}

void PorosRadSimp::indraz(int &ind, double &raz, double *serieTempo, int nserie) {
    for (int i = 0; i <= nserie - 1; i++) {
        if (i < nserie - 1) {
            if ((*vg1dSP).tempo >= serieTempo[i] && (*vg1dSP).tempo < serieTempo[i + 1]) {
                ind = i;
                raz = 1 - ((*vg1dSP).tempo - serieTempo[i]) / (serieTempo[i + 1] - serieTempo[i]);
                break;
            }
        } else if (i == nserie - 1) {
            ind = i;
            raz = 1;
        }
    }
}

void PorosRadSimp::atualizaCel(int i) {
    for (int j = 0; j < celula[i].flup.npseudo; j++)
        celula[i].flup.fracMol[j] = celula[i - 1].flup.fracMol[j];
    celula[i].flup.iCalculatedStockTankThermodynamicCondition =
        celula[i - 1].flup.iCalculatedStockTankThermodynamicCondition;
    celula[i].flup.dStockTankVaporMassFraction =
        celula[i - 1].flup.dStockTankVaporMassFraction;
    celula[i].flup.dStockTankLiquidDensity =
        celula[i - 1].flup.dStockTankLiquidDensity;
    celula[i].flup.dStockTankVaporDensity =
        celula[i - 1].flup.dStockTankVaporDensity;

    if (celula[i].flup.dStockTankLiquidDensity > 0.01) {
        celula[i].flup.API = 141.5 / (celula[i].flup.dStockTankLiquidDensity / 1000.) - 131.5;
    } else
        celula[i].flup.API = 50;
    celula[i].flup.Deng = celula[i].flup.dStockTankVaporDensity / 1.225;
    celula[i].flup.RGO = celula[i - 1].flup.RGO;
    celula[i].flup.IRGO = celula[i - 1].flup.IRGO;

    double tmed = tRes;
    double pmed = celula[i].pmed1;

    int veriI = i - 1;
    while ((celula[veriI].flup.dCalculatedBeta > 1 - (0.0 + 1e-15) ||
            celula[veriI].flup.dCalculatedBeta < (0.0 + 1e-15)) &&
           (veriI > 0))
        veriI--;
    if ((veriI == 0) && (celula[veriI].flup.dCalculatedBeta > 1 - (0.0 + 1e-15) || celula[veriI].flup.dCalculatedBeta < (0.0 + 1e-15)))
        veriI = i - 1;
    celula[i].flup.atualizaPropComp(pmed, tmed, celula[veriI].flup.dCalculatedBeta,
                                    celula[veriI].flup.oCalculatedLiqComposition,
                                    celula[veriI].flup.oCalculatedVapComposition, 0);
}

void PorosRadSimp::preparaTabDin() {
    for (int i = 0; i < ntabDin; i++) {
        int i0 = tabDin[i].celIni;
        int i1 = tabDin[i].celFim;
        tabDin[i].pmax = celula[i0].Pcamada;
        tabDin[i].pmin = celula[i0].Pcamada;
        tabDin[i].tmax = celula[i0].tRes;
        tabDin[i].tmin = celula[i0].tRes;
        for (int j = i0 + 1; j <= i1; j++) {
            if (celula[j].Pcamada < tabDin[i].pmin)
                tabDin[i].pmin = celula[j].Pcamada;
            else if (celula[j].Pcamada > tabDin[i].pmax)
                tabDin[i].pmax = celula[j].Pcamada;
            if (celula[j].tRes < tabDin[i].tmin)
                tabDin[i].tmin = celula[j].tRes;
            else if (celula[j].tRes > tabDin[i].tmax)
                tabDin[i].tmax = celula[j].tRes;
        }
        tabDin[i].pmax *= 1.2;
        tabDin[i].pmin *= 0.8;
        if (tabDin[i].tmin < -30)
            tabDin[i].tmin = -30;
        tabDin[i].delP = 5.;
        tabDin[i].delT = 5.;
        tabDin[i].npontosT = floor((tabDin[i].tmax - tabDin[i].tmin) / (tabDin[i].delT)) + 1;
        tabDin[i].npontosP = floor((tabDin[i].pmax - tabDin[i].pmin) / (tabDin[i].delP)) + 1;
        if (tabDin[i].npontosP <= 3)
            tabDin[i].npontosP = 4;
        tabDin[i].delP = (tabDin[i].pmax - tabDin[i].pmin) /
                         (tabDin[i].npontosP - 1);
        tabDin[i].delT = (tabDin[i].tmax - tabDin[i].tmin) /
                         (tabDin[i].npontosT - 1);
    }
    int i0 = tabDin[0].celIni;
    int i1 = tabDin[0].celFim;
    celula[i0].flup.atualizaPropCompStandard();
    double pmed = celula[i0].pmed1;
    double tmed = celula[i0].tRes;
    celula[i0].flup.atualizaPropComp(pmed, tmed, -1, NULL, NULL, 0);
    for (int i = i0 + 1; i <= i1; i++) {
        atualizaCel(i);
    }

    for (int j = 1; j < ntabDin; j++) {
        int i0 = tabDin[j].celIni;
        int i1 = tabDin[j].celFim;
        celula[i0].flup.atualizaPropCompStandard();
        tmed = tRes;
        pmed = celula[i0].pmed1;
        celula[i0].flup.atualizaPropComp(pmed, tmed, celula[i0 - 1].flup.dCalculatedBeta,
                                         celula[i0 - 1].flup.oCalculatedLiqComposition,
                                         celula[i0 - 1].flup.oCalculatedVapComposition, 0);
        for (int i = i0 + 1; i <= i1; i++) {
            for (int k = 0; k < celula[i].flup.npseudo; k++)
                celula[i].flup.fracMol[k] = celula[i - 1].flup.fracMol[k];
            atualizaCel(i);
        }
    }
    for (int i = 0; i < ntabDin; i++) {
        tabDin[i].rholF = new double *[tabDin[i].npontosP + 1];
        tabDin[i].rhogF = new double *[tabDin[i].npontosP + 1];
        tabDin[i].DrholDpF = new double *[tabDin[i].npontosP + 1];
        tabDin[i].DrhogDpF = new double *[tabDin[i].npontosP + 1];
        tabDin[i].DrholDtF = new double *[tabDin[i].npontosP + 1];
        tabDin[i].DrhogDtF = new double *[tabDin[i].npontosP + 1];
        tabDin[i].valBO = new double *[tabDin[i].npontosP + 1];
        tabDin[i].tit = new double *[tabDin[i].npontosP + 1];
        tabDin[i].rs = new double *[tabDin[i].npontosP + 1];
        tabDin[i].cplF = new double *[tabDin[i].npontosP + 1];
        tabDin[i].cpgF = new double *[tabDin[i].npontosP + 1];
        tabDin[i].valZ = new double *[tabDin[i].npontosP + 1];
        tabDin[i].HlF = new double *[tabDin[i].npontosP + 1];
        tabDin[i].HgF = new double *[tabDin[i].npontosP + 1];
        tabDin[i].valdZdT = new double *[tabDin[i].npontosP + 1];
        tabDin[i].valdZdP = new double *[tabDin[i].npontosP + 1];
        tabDin[i].viscO = new double *[tabDin[i].npontosP + 1];
        tabDin[i].viscG = new double *[tabDin[i].npontosP + 1];
        tabDin[i].PBF = new double[tabDin[i].npontosT];
        tabDin[i].TBF = new double[tabDin[i].npontosT];
        for (int k = 0; k < tabDin[i].npontosP + 1; k++) {
            tabDin[i].rholF[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].rhogF[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].DrholDpF[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].DrhogDpF[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].DrholDtF[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].DrhogDtF[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].valBO[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].tit[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].rs[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].cplF[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].cpgF[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].valZ[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].HlF[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].HgF[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].valdZdT[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].valdZdP[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].viscO[k] = new double[tabDin[i].npontosT + 1];
            tabDin[i].viscG[k] = new double[tabDin[i].npontosT + 1];
        }
        for (int k = 0; k < tabDin[i].npontosP + 1; k++) {
            for (int j = 0; j < tabDin[i].npontosT + 1; j++) {
                tabDin[i].rholF[k][j] = 0;
                tabDin[i].rhogF[k][j] = 0;
                tabDin[i].DrholDpF[k][j] = 0;
                tabDin[i].DrhogDpF[k][j] = 0;
                tabDin[i].DrholDtF[k][j] = 0;
                tabDin[i].DrhogDtF[k][j] = 0;
                tabDin[i].valBO[k][j] = 0;
                tabDin[i].tit[k][j] = 0;
                tabDin[i].rs[k][j] = 0;
                tabDin[i].cplF[k][j] = 0;
                tabDin[i].cpgF[k][j] = 0;
                tabDin[i].valZ[k][j] = 0;
                tabDin[i].HlF[k][j] = 0;
                tabDin[i].HgF[k][j] = 0;
                tabDin[i].valdZdT[k][j] = 0;
                tabDin[i].valdZdP[k][j] = 0;
                tabDin[i].viscO[k][j] = 0;
                tabDin[i].viscG[k][j] = 0;
            }
        }
        for (int k = 0; k < tabDin[i].npontosT; k++) {
            tabDin[i].PBF[k] = 0;
            tabDin[i].TBF[k] = 0;
        }
        tabDin[i].TBF[0] = tabDin[i].tmin;
        tabDin[i].rholF[0][1] = tabDin[i].tmin;
        tabDin[i].rhogF[0][1] = tabDin[i].tmin;
        tabDin[i].DrholDpF[0][1] = tabDin[i].tmin;
        tabDin[i].DrhogDpF[0][1] = tabDin[i].tmin;
        tabDin[i].DrholDtF[0][1] = tabDin[i].tmin;
        tabDin[i].DrhogDtF[0][1] = tabDin[i].tmin;
        tabDin[i].valBO[0][1] = tabDin[i].tmin;
        tabDin[i].tit[0][1] = tabDin[i].tmin;
        tabDin[i].rs[0][1] = tabDin[i].tmin;
        tabDin[i].cplF[0][1] = tabDin[i].tmin;
        tabDin[i].cpgF[0][1] = tabDin[i].tmin;
        tabDin[i].valZ[0][1] = tabDin[i].tmin;
        tabDin[i].HlF[0][1] = tabDin[i].tmin;
        tabDin[i].HgF[0][1] = tabDin[i].tmin;
        tabDin[i].valdZdT[0][1] = tabDin[i].tmin;
        tabDin[i].valdZdP[0][1] = tabDin[i].tmin;
        tabDin[i].viscO[0][1] = tabDin[i].tmin;
        tabDin[i].viscG[0][1] = tabDin[i].tmin;
        tabDin[i].rholF[1][0] = tabDin[i].pmin;
        tabDin[i].rhogF[1][0] = tabDin[i].pmin;
        tabDin[i].DrholDpF[1][0] = tabDin[i].pmin;
        tabDin[i].DrhogDpF[1][0] = tabDin[i].pmin;
        tabDin[i].DrholDtF[1][0] = tabDin[i].pmin;
        tabDin[i].DrhogDtF[1][0] = tabDin[i].pmin;
        tabDin[i].valBO[1][0] = tabDin[i].pmin;
        tabDin[i].tit[1][0] = tabDin[i].pmin;
        tabDin[i].rs[1][0] = tabDin[i].pmin;
        tabDin[i].cplF[1][0] = tabDin[i].pmin;
        tabDin[i].cpgF[1][0] = tabDin[i].pmin;
        tabDin[i].valZ[1][0] = tabDin[i].pmin;
        tabDin[i].HlF[1][0] = tabDin[i].pmin;
        tabDin[i].HgF[1][0] = tabDin[i].pmin;
        tabDin[i].valdZdT[1][0] = tabDin[i].pmin;
        tabDin[i].valdZdP[1][0] = tabDin[i].pmin;
        tabDin[i].viscO[1][0] = tabDin[i].pmin;
        tabDin[i].viscG[1][0] = tabDin[i].pmin;
        for (int k = 1; k < tabDin[i].npontosT; k++) {
            tabDin[i].TBF[k] = tabDin[i].TBF[k - 1] + tabDin[i].delT;
            tabDin[i].rholF[0][k + 1] = tabDin[i].rholF[0][k] + tabDin[i].delT;
            tabDin[i].rhogF[0][k + 1] = tabDin[i].rhogF[0][k] + tabDin[i].delT;
            tabDin[i].DrholDpF[0][k + 1] = tabDin[i].DrholDpF[0][k] + tabDin[i].delT;
            tabDin[i].DrhogDpF[0][k + 1] = tabDin[i].DrhogDpF[0][k] + tabDin[i].delT;
            tabDin[i].DrholDtF[0][k + 1] = tabDin[i].DrholDtF[0][k] + tabDin[i].delT;
            tabDin[i].DrhogDtF[0][k + 1] = tabDin[i].DrhogDtF[0][k] + tabDin[i].delT;
            tabDin[i].valBO[0][k + 1] = tabDin[i].valBO[0][k] + tabDin[i].delT;
            tabDin[i].tit[0][k + 1] = tabDin[i].tit[0][k] + tabDin[i].delT;
            tabDin[i].rs[0][k + 1] = tabDin[i].rs[0][k] + tabDin[i].delT;
            tabDin[i].cplF[0][k + 1] = tabDin[i].cplF[0][k] + tabDin[i].delT;
            tabDin[i].cpgF[0][k + 1] = tabDin[i].cpgF[0][k] + tabDin[i].delT;
            tabDin[i].valZ[0][k + 1] = tabDin[i].valZ[0][k] + tabDin[i].delT;
            tabDin[i].HlF[0][k + 1] = tabDin[i].HlF[0][k] + tabDin[i].delT;
            tabDin[i].HgF[0][k + 1] = tabDin[i].HgF[0][k] + tabDin[i].delT;
            tabDin[i].valdZdT[0][k + 1] = tabDin[i].valdZdT[0][k] + tabDin[i].delT;
            tabDin[i].valdZdP[0][k + 1] = tabDin[i].valdZdP[0][k] + tabDin[i].delT;
            tabDin[i].viscO[0][k + 1] = tabDin[i].viscO[0][k] + tabDin[i].delT;
            tabDin[i].viscG[0][k + 1] = tabDin[i].viscG[0][k] + tabDin[i].delT;
        }
        for (int k = 1; k < tabDin[i].npontosP; k++) {
            tabDin[i].rholF[k + 1][0] = tabDin[i].rholF[k][0] + tabDin[i].delP;
            tabDin[i].rhogF[k + 1][0] = tabDin[i].rhogF[k][0] + tabDin[i].delP;
            tabDin[i].DrholDpF[k + 1][0] = tabDin[i].DrholDpF[k][0] + tabDin[i].delP;
            tabDin[i].DrhogDpF[k + 1][0] = tabDin[i].DrhogDpF[k][0] + tabDin[i].delP;
            tabDin[i].DrholDtF[k + 1][0] = tabDin[i].DrholDtF[k][0] + tabDin[i].delP;
            tabDin[i].DrhogDtF[k + 1][0] = tabDin[i].DrhogDtF[k][0] + tabDin[i].delP;
            tabDin[i].valBO[k + 1][0] = tabDin[i].valBO[k][0] + tabDin[i].delP;
            tabDin[i].tit[k + 1][0] = tabDin[i].tit[k][0] + tabDin[i].delP;
            tabDin[i].rs[k + 1][0] = tabDin[i].rs[k][0] + tabDin[i].delP;
            tabDin[i].cplF[k + 1][0] = tabDin[i].cplF[k][0] + tabDin[i].delP;
            tabDin[i].cpgF[k + 1][0] = tabDin[i].cpgF[k][0] + tabDin[i].delP;
            tabDin[i].valZ[k + 1][0] = tabDin[i].valZ[k][0] + tabDin[i].delP;
            tabDin[i].HlF[k + 1][0] = tabDin[i].HlF[k][0] + tabDin[i].delP;
            tabDin[i].HgF[k + 1][0] = tabDin[i].HgF[k][0] + tabDin[i].delP;
            tabDin[i].valdZdT[k + 1][0] = tabDin[i].valdZdT[k][0] + tabDin[i].delP;
            tabDin[i].valdZdP[k + 1][0] = tabDin[i].valdZdP[k][0] + tabDin[i].delP;
            tabDin[i].viscO[k + 1][0] = tabDin[i].viscO[k][0] + tabDin[i].delP;
            tabDin[i].viscG[k + 1][0] = tabDin[i].viscG[k][0] + tabDin[i].delP;
        }
        // #pragma omp parallel for num_threads(ntrd)
        for (int k = 1; k < tabDin[i].npontosP + 1; k++) {
            ProFlu fluF;
            for (int j = 1; j < tabDin[i].npontosT + 1; j++) {
                double pres = tabDin[i].rholF[k][0];
                double temp = tabDin[i].rholF[0][j];
                int indIni = tabDin[i].celIni;
                fluF = celula[indIni].flup;
                if (j == 1)
                    fluF.atualizaPropComp(pres, temp, -1, NULL, NULL, 0);
                else
                    fluF.atualizaPropComp(pres, temp, fluF.dCalculatedBeta, fluF.oCalculatedLiqComposition,
                                          fluF.oCalculatedVapComposition, 0);
                tabDin[i].rholF[k][j] = fluF.MasEspoleo(pres, temp);
                tabDin[i].rhogF[k][j] = fluF.MasEspGas(pres, temp);
                tabDin[i].DrhogDpF[k][j] = fluF.drhodp(pres, temp);
                tabDin[i].DrholDtF[k][j] = fluF.DrholDT(pres, temp);
                tabDin[i].DrhogDtF[k][j] = fluF.drhodt(pres, temp);
                tabDin[i].valBO[k][j] = fluF.BOFunc(pres, temp);
                tabDin[i].valZ[k][j] = fluF.Zdran(pres, temp);
                tabDin[i].valdZdT[k][j] = fluF.DZDT(pres, temp);
                tabDin[i].valdZdP[k][j] = fluF.DZDP(pres, temp);
                tabDin[i].tit[k][j] = fluF.FracMass(pres, temp);
                tabDin[i].rs[k][j] = fluF.RS(pres, temp);
                tabDin[i].cplF[k][j] = fluF.CalorLiq(pres, temp);
                tabDin[i].cpgF[k][j] = fluF.CalorGas(pres, temp);
                tabDin[i].HlF[k][j] = fluF.EntalpLiq(pres, temp);
                tabDin[i].HgF[k][j] = fluF.EntalpGas(pres, temp);
                tabDin[i].viscO[k][j] = fluF.ViscOleo(pres, temp);
                if (k == tabDin[i].npontosP)
                    tabDin[i].PBF[j - 1] = fluF.PB(pres, temp);
            }
        }
    }

    for (int i = 0; i < ntabDin; i++) {
        int i0 = tabDin[i].celIni;
        int i1 = tabDin[i].celFim;
        for (int j = i0; j <= i1; j++) {
            celula[j].flup.tabDin.TBF = tabDin[i].TBF;
            celula[j].flup.tabDin.PBF = tabDin[i].PBF;
            celula[j].flup.tabDin.rholF = tabDin[i].rholF;
            celula[j].flup.tabDin.rhogF = tabDin[i].rhogF;
            celula[j].flup.tabDin.DrholDpF = tabDin[i].DrholDpF;
            celula[j].flup.tabDin.DrhogDpF = tabDin[i].DrhogDpF;
            celula[j].flup.tabDin.DrholDtF = tabDin[i].DrholDtF;
            celula[j].flup.tabDin.DrhogDtF = tabDin[i].DrhogDtF;
            celula[j].flup.tabDin.valBO = tabDin[i].valBO;
            celula[j].flup.tabDin.tit = tabDin[i].tit;
            celula[j].flup.tabDin.rs = tabDin[i].rs;
            celula[j].flup.tabDin.cplF = tabDin[i].cplF;
            celula[j].flup.tabDin.cpgF = tabDin[i].cpgF;
            celula[j].flup.tabDin.valZ = tabDin[i].valZ;
            celula[j].flup.tabDin.HlF = tabDin[i].HlF;
            celula[j].flup.tabDin.HgF = tabDin[i].HgF;
            celula[j].flup.tabDin.valdZdT = tabDin[i].valdZdT;
            celula[j].flup.tabDin.valdZdP = tabDin[i].valdZdP;
            celula[j].flup.tabDin.viscO = tabDin[i].viscO;
            celula[j].flup.tabDin.viscG = tabDin[i].viscG;
            celula[j].flup.tabDin.delP = tabDin[i].delP;
            celula[j].flup.tabDin.delT = tabDin[i].delT;
            celula[j].flup.tabDin.npontosP = tabDin[i].npontosP;
            celula[j].flup.tabDin.npontosT = tabDin[i].npontosT;
            celula[j].flup.tabDin.pmax = tabDin[i].pmax;
            celula[j].flup.tabDin.pmin = tabDin[i].pmin;
            celula[j].flup.tabDin.tmax = tabDin[i].tmax;
            celula[j].flup.tabDin.tmin = tabDin[i].tmin;
        }
    }

    for (int i = 0; i <= ncel; i++)
        celula[i].flup.tabelaDinamica = 1;
}

void PorosRadSimp::auxMiniTab(ProFlu &flui) {
    ProFlu fluC;
    fluC = flui;
    fluC.atualizaPropCompStandard();
    if (fluC.dCalculatedBeta > 0. && fluC.dCalculatedBeta < 1.)
        fluC.atualizaPropComp(flui.miniTabDin.pmin, flui.miniTabDin.tmin,
                              fluC.dCalculatedBeta, fluC.oCalculatedLiqComposition,
                              fluC.oCalculatedVapComposition, 0);
    else
        fluC.atualizaPropComp(flui.miniTabDin.pmin, flui.miniTabDin.tmin, -1, NULL, NULL, 0);
    flui.miniTabDin.rholF[0][0] =
        fluC.MasEspoleo(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.rhogF[0][0] =
        fluC.MasEspGas(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.DrhogDpF[0][0] =
        fluC.drhodp(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.DrholDtF[0][0] =
        fluC.DrholDT(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.DrhogDtF[0][0] =
        fluC.drhodt(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.valBO[0][0] =
        fluC.BOFunc(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.valZ[0][0] =
        fluC.Zdran(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.valdZdT[0][0] =
        fluC.DZDT(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.valdZdP[0][0] =
        fluC.DZDP(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.tit[0][0] =
        fluC.FracMass(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.rs[0][0] =
        fluC.RS(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.cplF[0][0] =
        fluC.CalorLiq(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.cpgF[0][0] =
        fluC.CalorGas(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.HlF[0][0] =
        fluC.EntalpLiq(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.HgF[0][0] =
        fluC.EntalpGas(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    flui.miniTabDin.PBF[0] =
        fluC.PB(flui.miniTabDin.pmin, flui.miniTabDin.tmin);
    if (fluC.dCalculatedBeta > 0. && fluC.dCalculatedBeta < 1.)
        fluC.atualizaPropComp(flui.miniTabDin.pmin, flui.miniTabDin.tmax,
                              fluC.dCalculatedBeta, fluC.oCalculatedLiqComposition,
                              fluC.oCalculatedVapComposition, 0);
    else
        fluC.atualizaPropComp(flui.miniTabDin.pmin, flui.miniTabDin.tmax, -1, NULL, NULL, 0);
    flui.miniTabDin.rholF[0][1] =
        fluC.MasEspoleo(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.rhogF[0][1] =
        fluC.MasEspGas(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.DrhogDpF[0][1] =
        fluC.drhodp(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.DrholDtF[0][1] =
        fluC.DrholDT(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.DrhogDtF[0][1] =
        fluC.drhodt(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.valBO[0][1] =
        fluC.BOFunc(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.valZ[0][1] =
        fluC.Zdran(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.valdZdT[0][1] =
        fluC.DZDT(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.valdZdP[0][1] =
        fluC.DZDP(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.tit[0][1] =
        fluC.FracMass(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.rs[0][1] =
        fluC.RS(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.cplF[0][1] =
        fluC.CalorLiq(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.cpgF[0][1] =
        fluC.CalorGas(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.HlF[0][1] =
        fluC.EntalpLiq(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.HgF[0][1] =
        fluC.EntalpGas(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    flui.miniTabDin.PBF[1] =
        fluC.PB(flui.miniTabDin.pmin, flui.miniTabDin.tmax);
    if (fluC.dCalculatedBeta > 0. && fluC.dCalculatedBeta < 1.)
        fluC.atualizaPropComp(flui.miniTabDin.pmax, flui.miniTabDin.tmin,
                              fluC.dCalculatedBeta, fluC.oCalculatedLiqComposition,
                              fluC.oCalculatedVapComposition, 0);
    else
        fluC.atualizaPropComp(flui.miniTabDin.pmax, flui.miniTabDin.tmin, -1, NULL, NULL, 0);
    flui.miniTabDin.rholF[1][0] =
        fluC.MasEspoleo(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.rhogF[1][0] =
        fluC.MasEspGas(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.DrhogDpF[1][0] =
        fluC.drhodp(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.DrholDtF[1][0] =
        fluC.DrholDT(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.DrhogDtF[1][0] =
        fluC.drhodt(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.valBO[1][0] =
        fluC.BOFunc(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.valZ[1][0] =
        fluC.Zdran(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.valdZdT[1][0] =
        fluC.DZDT(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.valdZdP[1][0] =
        fluC.DZDP(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.tit[1][0] =
        fluC.FracMass(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.rs[1][0] =
        fluC.RS(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.cplF[1][0] =
        fluC.CalorLiq(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.cpgF[1][0] =
        fluC.CalorGas(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.HlF[1][0] =
        fluC.EntalpLiq(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    flui.miniTabDin.HgF[1][0] =
        fluC.EntalpGas(flui.miniTabDin.pmax, flui.miniTabDin.tmin);
    if (fluC.dCalculatedBeta > 0. && fluC.dCalculatedBeta < 1.)
        fluC.atualizaPropComp(flui.miniTabDin.pmax, flui.miniTabDin.tmax,
                              fluC.dCalculatedBeta, fluC.oCalculatedLiqComposition,
                              fluC.oCalculatedVapComposition, 0);
    else
        fluC.atualizaPropComp(flui.miniTabDin.pmax, flui.miniTabDin.tmax, -1, NULL, NULL, 0);
    flui.miniTabDin.rholF[1][1] =
        fluC.MasEspoleo(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.rhogF[1][1] =
        fluC.MasEspGas(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.DrhogDpF[1][1] =
        fluC.drhodp(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.DrholDtF[1][1] =
        fluC.DrholDT(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.DrhogDtF[1][1] =
        fluC.drhodt(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.valBO[1][1] =
        fluC.BOFunc(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.valZ[1][1] =
        fluC.Zdran(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.valdZdT[1][1] =
        fluC.DZDT(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.valdZdP[1][1] =
        fluC.DZDP(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.tit[1][1] =
        fluC.FracMass(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.rs[1][1] =
        fluC.RS(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.cplF[1][1] =
        fluC.CalorLiq(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.cpgF[1][1] =
        fluC.CalorGas(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.HlF[1][1] =
        fluC.EntalpLiq(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
    flui.miniTabDin.HgF[1][1] =
        fluC.EntalpGas(flui.miniTabDin.pmax, flui.miniTabDin.tmax);
}

void PorosRadSimp::geraMiniTabFlu() {
    flup.miniTabDin.pmax = pInt + 10;
    flup.miniTabDin.pmin = pInt - 10;
    flup.miniTabDin.tmax = tRes + 1;
    flup.miniTabDin.tmin = tRes - 1;
    flup.atualizaPropCompStandard();
    if (flup.dCalculatedBeta > 0. && flup.dCalculatedBeta < 1.)
        flup.atualizaPropComp(pInt, tRes,
                              flup.dCalculatedBeta, flup.oCalculatedLiqComposition,
                              flup.oCalculatedVapComposition, 0);
    else
        flup.atualizaPropComp(pInt, tRes, -1, NULL, NULL, 0);
    auxMiniTab(flup);
    int ncelRad = ncel;
    for (int j = 0; j < ncelRad; j++) {
        celula[j].flup.miniTabDin.pmax = celula[j].Pcamada + 10;
        celula[j].flup.miniTabDin.pmin = celula[j].Pcamada - 10;
        celula[j].flup.miniTabDin.tmax = tRes + 1;
        celula[j].flup.miniTabDin.tmin = tRes - 1;
        celula[j].flup.atualizaPropCompStandard();
        if (celula[j].flup.dCalculatedBeta > 0. &&
            celula[j].flup.dCalculatedBeta < 1.)
            celula[j].flup.atualizaPropComp(celula[j].Pcamada,
                                            celula[j].tRes,
                                            celula[j].flup.dCalculatedBeta,
                                            celula[j].flup.oCalculatedLiqComposition,
                                            celula[j].flup.oCalculatedVapComposition, 0);
        else
            celula[j].flup.atualizaPropComp(celula[j].Pcamada,
                                            celula[j].tRes, -1, NULL, NULL, 0);
        auxMiniTab(celula[j].flup);
    }
}

void PorosRadSimp::trackingRGO() {

    Vcr<double> rgo(ncel);
    Vcr<double> dg(ncel);
    Vcr<double> yco2(ncel);
    Vcr<double> API(ncel);
    Vcr<double> BSW(ncel);
    Vcr<double> denag(ncel);

    for (int i = 1; i < ncel-1; i++) {
        double MultOe;
        double MultOd;
        double poro1B=celula[i].poro*(1-celula[i].compresPoro*(celula[i].Pcamada-celula[i].presRes2));
        double at = M_PI*(celula[i].rQcamadaR*celula[i].rQcamadaR-celula[i].rQcamadaL*celula[i].rQcamadaL)*poro1B;
        double dx = celula[i].drQ;
        dx=1;

        double rgo0;
        double betI0;
        double bo0;
        double ba0;
        double bsw0;
        double rs0;
        double dg0O;
        double yco20O;
        double API0;
        double BSW0;
        double denag0;
        double viscL0;
        double viscH0;
        double razdgd0;
        double razdgl0;

        if (i > 0 && celula[i].QcamadaL <= 0.){
        	//betI0 = celula[i-1].AguaLivreFrac;
        	betI0 = celula[i-1].sW-celula[i].satConata;
            rgo0 = celula[i-1].flup.RGO;
            rs0 = celula[i-1].flup.RS(celula[i].PcamadaL, tRes);
            bo0 = celula[i-1].flup.BOFunc(celula[i].PcamadaL,tRes, rs0);
            if (bo0 < 1e-15)  bo0 = 1e-15;
            ba0 = celula[i-1].flup.BAFunc(celula[i].PcamadaL, tRes);
            bsw0 = celula[i-1].flup.BSW * ba0 / (bo0 + ba0 * celula[i-1].flup.BSW - celula[i-1].flup.BSW * bo0);
            rs0 = rs0 * 6.29 / 35.31467;
            dg0O = celula[i-1].flup.Deng;
            razdgd0 = 1.;
            razdgl0 = 1.;
            yco20O = celula[i-1].flup.yco2;
            API0 = celula[i-1].flup.API;
            BSW0 = celula[i-1].flup.BSW;
            denag0 = celula[i-1].flup.Denag;
        }
        else{
            //betI0 = celula[i].AguaLivreFrac;
        	betI0 = celula[i].sW-celula[i].satConata;
            rgo0 = celula[i].flup.RGO;
            rs0 = celula[i].flup.RS(celula[i].Pcamada, tRes);
            bo0 = celula[i].flup.BOFunc(celula[i].Pcamada,tRes, rs0);
            if (bo0 < 1e-15)  bo0 = 1e-15;
            ba0 = celula[i].flup.BAFunc(celula[i].Pcamada, tRes);
            bsw0 = celula[i].flup.BSW * ba0 / (bo0 + ba0 * celula[i].flup.BSW - celula[i].flup.BSW * bo0);
            rs0 = rs0 * 6.29 / 35.31467;
            dg0O = celula[i].flup.Deng;
            razdgd0 = 1.;
            razdgl0 = 1.;
            yco20O = celula[i].flup.yco2;
            API0 = celula[i].flup.API;
            BSW0 = celula[i].flup.BSW;
            denag0 = celula[i].flup.Denag;
        }
        double rgo1;
        double betI1;
        double rs1;
        double bo1;
        double ba1;
        double bsw1;
        double dg1O;
        double yco21O;
        double API1;
        double BSW1;
        double denag1;
        double razdgd1;
        double razdgl1;
        if (celula[i].QcamadaR <= 0.){
        	rgo1 = celula[i].flup.RGO;
        	//betI1 = celula[i].AguaLivreFrac;
        	betI1 = celula[i].sW-celula[i].satConata;
        	rs1 = celula[i].flup.RS(celula[i].Pcamada, tRes);
        	bo1 = celula[i].flup.BOFunc(celula[i].Pcamada, tRes, rs1);
        	ba1 = celula[i].flup.BAFunc(celula[i].Pcamada, tRes);
        	bsw1 = celula[i].flup.BSW * ba1 / (bo1 + ba1 * celula[i].flup.BSW - celula[i].flup.BSW * bo1);
        	rs1 = rs1 * 6.29 / 35.31467;
        	dg1O = celula[i].flup.Deng;
        	yco21O = celula[i].flup.yco2;
        	API1 = celula[i].flup.API;
        	BSW1 = celula[i].flup.BSW;
        	denag1 = celula[i].flup.Denag;
        	razdgd1 = 1.;
        	razdgl1 = 1.;
        }
        else{
            //betI1 = celula[i + 1].AguaLivreFrac; // testeBeta
        	betI1 = celula[i + 1].sW-celula[i].satConata;
            rgo1 = celula[i + 1].flup.RGO;
            rs1 = celula[i + 1].flup.RS(celula[i+1].Pcamada, tRes);
            bo1 = celula[i + 1].flup.BOFunc(celula[i+1].Pcamada, tRes, rs1);
            if (bo1 < 1e-15) bo1 = 1e-15;
            ba1 = celula[i + 1].flup.BAFunc(celula[i+1].Pcamada, tRes);
            bsw1 = celula[i + 1].flup.BSW * ba1 / (bo1 + ba1 * celula[i + 1].flup.BSW - celula[i + 1].flup.BSW * bo1);
            rs1 = rs1 * 6.29 / 35.31467;
            dg1O = celula[i + 1].flup.Deng;
            razdgd1 = 1.;
            razdgl1 = 1.;
            yco21O = celula[i + 1].flup.yco2;
            API1 = celula[i + 1].flup.API;
            BSW1 = celula[i + 1].flup.BSW;
            denag1 = celula[i + 1].flup.Denag;
        }

        double rhog0;
        double rhogST0;
        double dg0G;
        double yco20G;

        rhog0 = celula[i].rhogP;
        rhogST0 = celula[i].flup.Deng * 1.225;
        dg0G = celula[i].flup.Deng;
        yco20G = celula[i].flup.yco2;

        double rhog1 = celula[i].rhogP;
        double rhogST1 = celula[i].flup.Deng * 1.225;
        double dg1G = celula[i].flup.Deng;
        double yco21G = celula[i].flup.yco2;
        if (celula[i].QcamadaR > 0.) {
            rhog1 = celula[i+1].rhogP1;
            rhogST1 = celula[i + 1].flup.Deng * 1.225;
            dg1G = celula[i + 1].flup.Deng;
            yco21G = celula[i + 1].flup.yco2;
        }

        double hol = 1. - celula[i].alf;
        //double bet = celula[i].AguaLivreFrac;
        double bet = celula[i].sW-celula[i].satConata;
        double rholST = (1 - celula[i].flup.BSW) *
        		(1000 * 141.5 / (131.5 + celula[i].flup.API)) + celula[i].flup.BSW * 1000 * celula[i].flup.Denag;
        double rhog = celula[i].rhogP;
        double rhogST = celula[i].flup.Deng * 1.225;
        double rs = celula[i].flup.RS(celula[i].Pcamada, tRes);
        double razdgd = 1.;
        double razdgl = 1.;
        double bo = celula[i].flup.BOFunc(celula[i].Pcamada, tRes, rs);
        double ba = celula[i].flup.BAFunc(celula[i].Pcamada, tRes);
        double bsw = celula[i].flup.BSW * ba / (bo + ba * celula[i].flup.BSW - celula[i].flup.BSW * bo);
        rs = rs * 6.29 / 35.31467;

        double dgini = celula[i].flup.Deng;
        double yco2ini = celula[i].flup.yco2;
        double rgoini = celula[i].flup.RGO;
        double APIini = celula[i].flup.API;
        double BSWini = celula[i].flup.BSW;
        double denagini = celula[i].flup.Denag;

        MultOe = 0.;
        if (celula[i].flup.dStockTankVaporMassFraction < 1. - 1e-15)
        	MultOe = -(celula[i].QfcamadaL*(1.-celula[i].alf0)) * (1 - bsw0)  * rs0 / bo0;
        MultOd = 0.;
        if (celula[i + 1].flup.dStockTankVaporMassFraction < 1. - 1e-15)
        	MultOd = -(celula[i].QfcamadaR*(1.-celula[i].alf1))* (1 - bsw1) * rs1 / bo1;
        double MultGe = -(celula[i].QfcamadaR*(celula[i].alf1)) * razdgl0 / (rhogST0);
        double MultGd = -(celula[i].QfcamadaR*(celula[i].alf1)) * razdgl1 / (rhogST1);
        double volleveFim = (((1 - hol) * rhog * razdgl / (rhogST)) + hol * (1 - bet) * (1. - bsw) * rs * razdgd / (bo));
        if (volleveFim < 1e-15)
            volleveFim = 0.;
        double residuo = (volleveFim - celula[i].VolLeveST) * at / dt + (MultOd - MultOe) / dx + (MultGd - MultGe) / dx;
        double volpesFim = hol * (1 - bet) * (1 - bsw) / bo;
        double volaguaFim = hol * (1 - bet) * bsw; // nao deveria ser dividido por Bo???????????
        double MultPe = 0.;
        double MultPd = 0.;
        double residuoP = 0.;
        double MultAe = 0.;
        double MultAd = 0.;
        double residuoA;
        MultPe = 0.;
        if (celula[i].flup.dStockTankVaporMassFraction < 1. - 1e-15)
            MultPe = -(celula[i].QfcamadaL*(1.-celula[i].alf0)) * (1 - bsw0) / bo0;
        MultPd = 0.;
        if (celula[i + 1].flup.dStockTankVaporMassFraction < 1. - 1e-15)
            MultPd = -(celula[i].QfcamadaR*(1.-celula[i].alf1)) * (1 - bsw1) / bo1;
        residuoP = (volpesFim - celula[i].VolPesaST) * at / dt + (MultPd - MultPe) / dx;
        MultAe = 0.;
        if (celula[i].flup.dStockTankVaporMassFraction < 1. - 1e-15)
            MultAe = -(celula[i].QfcamadaL*(1.-celula[i].alf0)) * bsw0 / bo0;
        MultAd = 0.;
        if (celula[i + 1].flup.dStockTankVaporMassFraction < 1. - 1e-15)
            MultAd = -(celula[i].QfcamadaR*(1.-celula[i].alf1)) * bsw1 / bo1;
        residuoA = (volaguaFim - celula[i].VolAguaST) * at / dt + (MultAd - MultAe) / dx;
        rgo[i] = (*vg1dSP).RGOMax;
        if (hol > (*vg1dSP).localtiny && bet < (1. - (*vg1dSP).localtiny) && bsw < (1. - (*vg1dSP).localtiny)) {
            rgo[i] = (volleveFim - residuo * dt / at) * bo / (hol * (1 - bet) * (1 - bsw));
            if (rgo[i] > (*vg1dSP).RGOMax)
                rgo[i] = (*vg1dSP).RGOMax;
        } else if (bet >= (1. - (*vg1dSP).localtiny) || bsw >= (1. - (*vg1dSP).localtiny))
            rgo[i] = 0.;
        else
            rgo[i] = (*vg1dSP).RGOMax;

        if (volleveFim > 1e-5 && celula[i].flup.flashCompleto == 0 && (((MultGd < 0 || MultGe > 0) || (MultOd < 0 || MultOe > 0)))) {
            dg[i] = (dt * (1. * dgini * residuo - (dg1O * MultOd - dg0O * MultOe) / dx - (dg1G * MultGd - dg0G * MultGe) / dx) + dgini * celula[i].VolLeveST * at) /
                    (volleveFim * at - 0. * residuo * dt);
            yco2[i] = (dt * (1. * yco2ini * residuo - (yco21O * MultOd - yco20O * MultOe) / dx - (yco21G * MultGd - yco20G * MultGe) / dx) + yco2ini * celula[i].VolLeveST * at) /
                      (volleveFim * at - 0. * residuo * dt);
            if (yco2[i] < 0.)
                yco2[i] = 0.;
            else if (yco2[i] > 1.)
                yco2[i] = 1.;
        } else {
            dg[i] = dgini;
            yco2[i] = yco2ini;
        }
        if ((celula[i].flup.flashCompleto == 0)) {
            if (volpesFim > 1e-3 && ((-MultPd < 0 || -MultPe > 0))) {
                double denmixSTDini = 141.5 / (131.5 + APIini);
                double denmixSTD1 = 141.5 / (131.5 + API1);
                double denmixSTD0 = 141.5 / (131.5 + API0);
                API[i] = (dt * (denmixSTDini * residuoP - (denmixSTD1 * MultPd - denmixSTD0 * MultPe) / dx) +
                		denmixSTDini * celula[i].VolPesaST * at) / (volpesFim * at - 0. * residuoP * dt);
                API[i] = 141.5 / API[i] - 131.5;
            } else {
                API[i] = APIini;
            }
        }
        if ((volaguaFim + volpesFim) > 1e-3 && ((-MultPd < 0 || -MultPe > 0) || (-MultAd < 0 || -MultAe > 0))) {
                BSW[i] = (dt * (1. * BSWini * (residuoA + residuoP) - (BSW1 * (MultAd + MultPd) -
                		BSW0 * (MultAe + MultPe)) / dx) + BSWini * (celula[i].VolAguaST + celula[i].VolPesaST) * at) /
                         ((volaguaFim + volpesFim) * at);
                if((volaguaFim) > 1e-3)
                denag[i] = (dt * (denagini * (residuoA) - (denag1 * (MultAd)-denag0 * (MultAe)) / dx) +
                			denagini * (celula[i].VolAguaST) * at) /((volaguaFim)*at);
                else denag[i] = celula[i].flup.Denag;
                if (BSW[i] < 0.)
                    BSW[i] = 0.;
                else if (BSW[i] > 1.)
                    BSW[i] = 1.;
                if (denag[i] < 1.)
                    denag[i] = 1.;
            } else
                BSW[i] = BSWini;
            denag[i] = denagini;
        celula[i].VolLeveST = volleveFim;
        celula[i].VolPesaST = volpesFim;
        celula[i].VolAguaST = volaguaFim;
    }
    for (int i = 1; i < ncel - 1; i++) {
    	celula[i].flup.RGO = rgo[i];
        if (celula[i].flup.flashCompleto == 0) {
            celula[i].flup.Deng = dg[i];
            if ((celula[i].flup.Deng > 5 || celula[i].flup.Deng < 0))
                celula[i].flup.Deng = celula[i - 1].flup.Deng;
            celula[i].flup.yco2 = yco2[i];
        }
        celula[i].flup.BSW = BSW[i];
        celula[i].flup.Denag = denag[i];
        if (celula[i].flup.flashCompleto == 0) {
                celula[i].flup.API = API[i];
        }
        if (celula[i].flup.flashCompleto == 0)
            celula[i].flup.RenovaFluido();
    }
}

void PorosRadSimp::defineDT(int perm) {
    int ind = 0;
    double raz;
    double delt;
    if (perm == 0) {
        indrazT(ind, raz);
        double inf = temp.dtmax[ind];
        double sup;
        if (ind < temp.parserie - 1) {
            sup = temp.dtmax[ind + 1];
            delt = (inf * raz + (1 - raz) * sup);
        } else
            delt = temp.dtmax[ind];

        dt = delt;
    } else {
        dt = 1. * temp.dtmax[0];
    }

    for (int i = 0; i < ncel; i++) {
        delt = 0.8 * celula[i].cflA();
        if (dt > delt)
            dt = delt;
    }

    for (int i = 0; i < ncel; i++) {
        celula[i].dt = dt;
        celula[i].dtSF = dt;
        celula[i].dtSW = dt;
    }
}

void PorosRadSimp::armazenaP() {
    int idisc = 0;

    celula[idisc].PcamadaRsP=celula[idisc].PcamadaR;
    celula[idisc].PcamadasP=celula[idisc].Pcamada;
    celula[idisc].PcamadaLsP=celula[idisc].PcamadaL;
    celula[idisc].QcamadaRsP=celula[idisc].QcamadaR;
    celula[idisc].QcamadaLsP=celula[idisc].QcamadaL;

    celula[idisc].QwcamadaRsP=celula[idisc].QwcamadaR;
    celula[idisc].QwcamadaLsP=celula[idisc].QwcamadaL;
    celula[idisc].QfcamadaRsP=celula[idisc].QfcamadaR;
    celula[idisc].QfcamadaLsP=celula[idisc].QfcamadaL;
    celula[idisc].QgcamadaRsP=celula[idisc].QgcamadaR;
    celula[idisc].QgcamadaLsP=celula[idisc].QgcamadaL;

    for (int i = 1; i < ncel; i++) {
        celula[idisc].PcamadaRsP=celula[idisc].PcamadaR;
        celula[idisc].PcamadasP=celula[idisc].Pcamada;
        celula[idisc].PcamadaLsP=celula[idisc].PcamadaL;
        celula[idisc].QcamadaRsP=celula[idisc].QcamadaR;
        celula[idisc].QcamadaLsP=celula[idisc].QcamadaL;

        celula[idisc].QwcamadaRsP=celula[idisc].QwcamadaR;
        celula[idisc].QwcamadaLsP=celula[idisc].QwcamadaL;
        celula[idisc].QfcamadaRsP=celula[idisc].QfcamadaR;
        celula[idisc].QfcamadaLsP=celula[idisc].QfcamadaL;
        celula[idisc].QgcamadaRsP=celula[idisc].QgcamadaR;
        celula[idisc].QgcamadaLsP=celula[idisc].QgcamadaL;
    }
}

void PorosRadSimp::armazenaF() {
    int idisc = 0;

    celula[idisc].PcamadaRsF=celula[idisc].PcamadaR;
    celula[idisc].PcamadasF=celula[idisc].Pcamada;
    celula[idisc].PcamadaLsF=celula[idisc].PcamadaL;
    celula[idisc].QcamadaRsF=celula[idisc].QcamadaR;
    celula[idisc].QcamadaLsF=celula[idisc].QcamadaL;

    celula[idisc].QwcamadaRsF=celula[idisc].QwcamadaR;
    celula[idisc].QwcamadaLsF=celula[idisc].QwcamadaL;
    celula[idisc].QfcamadaRsF=celula[idisc].QfcamadaR;
    celula[idisc].QfcamadaLsF=celula[idisc].QfcamadaL;
    celula[idisc].QgcamadaRsF=celula[idisc].QgcamadaR;
    celula[idisc].QgcamadaLsF=celula[idisc].QgcamadaL;

    for (int i = 1; i < ncel; i++) {
        celula[idisc].PcamadaRsF=celula[idisc].PcamadaR;
        celula[idisc].PcamadasF=celula[idisc].Pcamada;
        celula[idisc].PcamadaLsF=celula[idisc].PcamadaL;
        celula[idisc].QcamadaRsF=celula[idisc].QcamadaR;
        celula[idisc].QcamadaLsF=celula[idisc].QcamadaL;

        celula[idisc].QwcamadaRsF=celula[idisc].QwcamadaR;
        celula[idisc].QwcamadaLsF=celula[idisc].QwcamadaL;
        celula[idisc].QfcamadaRsF=celula[idisc].QfcamadaR;
        celula[idisc].QfcamadaLsF=celula[idisc].QfcamadaL;
        celula[idisc].QgcamadaRsF=celula[idisc].QgcamadaR;
        celula[idisc].QgcamadaLsF=celula[idisc].QgcamadaL;
    }
}

void PorosRadSimp::feiticoDoTempo() {
    int idisc = 0;

    celula[idisc].PcamadaR=celula[idisc].PcamadaRsP;
    celula[idisc].Pcamada=celula[idisc].PcamadasP;
    celula[idisc].PcamadaL=celula[idisc].PcamadaLsP;
    celula[idisc].QcamadaR=celula[idisc].QcamadaRsP;
    celula[idisc].QcamadaL=celula[idisc].QcamadaLsP;

    celula[idisc].QwcamadaR=celula[idisc].QwcamadaRsP;
    celula[idisc].QwcamadaL=celula[idisc].QwcamadaLsP;
    celula[idisc].QfcamadaR=celula[idisc].QfcamadaRsP;
    celula[idisc].QfcamadaL=celula[idisc].QfcamadaLsP;
    celula[idisc].QgcamadaR=celula[idisc].QgcamadaRsP;
    celula[idisc].QgcamadaL=celula[idisc].QgcamadaLsP;

    for (int i = 1; i < ncel; i++) {
        celula[idisc].PcamadaR=celula[idisc].PcamadaRsP;
        celula[idisc].Pcamada=celula[idisc].PcamadasP;
        celula[idisc].PcamadaL=celula[idisc].PcamadaLsP;
        celula[idisc].QcamadaR=celula[idisc].QcamadaRsP;
        celula[idisc].QcamadaL=celula[idisc].QcamadaLsP;

        celula[idisc].QwcamadaR=celula[idisc].QwcamadaRsP;
        celula[idisc].QwcamadaL=celula[idisc].QwcamadaLsP;
        celula[idisc].QfcamadaR=celula[idisc].QfcamadaRsP;
        celula[idisc].QfcamadaL=celula[idisc].QfcamadaLsP;
        celula[idisc].QgcamadaR=celula[idisc].QgcamadaRsP;
        celula[idisc].QgcamadaL=celula[idisc].QgcamadaLsP;
    }
}

void PorosRadSimp::deVoltaParaOFuturo() {
    int idisc = 0;

    celula[idisc].PcamadaR=celula[idisc].PcamadaRsF;
    celula[idisc].Pcamada=celula[idisc].PcamadasF;
    celula[idisc].PcamadaL=celula[idisc].PcamadaLsF;
    celula[idisc].QcamadaR=celula[idisc].QcamadaRsF;
    celula[idisc].QcamadaL=celula[idisc].QcamadaLsF;

    celula[idisc].QwcamadaR=celula[idisc].QwcamadaRsF;
    celula[idisc].QwcamadaL=celula[idisc].QwcamadaLsF;
    celula[idisc].QfcamadaR=celula[idisc].QfcamadaRsF;
    celula[idisc].QfcamadaL=celula[idisc].QfcamadaLsF;
    celula[idisc].QgcamadaR=celula[idisc].QgcamadaRsF;
    celula[idisc].QgcamadaL=celula[idisc].QgcamadaLsF;

    for (int i = 1; i < ncel; i++) {
        celula[idisc].PcamadaR=celula[idisc].PcamadaRsF;
        celula[idisc].Pcamada=celula[idisc].PcamadasF;
        celula[idisc].PcamadaL=celula[idisc].PcamadaLsF;
        celula[idisc].QcamadaR=celula[idisc].QcamadaRsF;
        celula[idisc].QcamadaL=celula[idisc].QcamadaLsF;

        celula[idisc].QwcamadaR=celula[idisc].QwcamadaRsF;
        celula[idisc].QwcamadaL=celula[idisc].QwcamadaLsF;
        celula[idisc].QfcamadaR=celula[idisc].QfcamadaRsF;
        celula[idisc].QfcamadaL=celula[idisc].QfcamadaLsF;
        celula[idisc].QgcamadaR=celula[idisc].QgcamadaRsF;
        celula[idisc].QgcamadaL=celula[idisc].QgcamadaLsF;
    }
}

void PorosRadSimp::atualizaIni() {
    int idisc = 0;
    celula[idisc].Pini = celula[idisc].Pcamada;
    celula[idisc].QiniR = celula[idisc].QcamadaR;
    celula[idisc].Qfini = celula[idisc].QfcamadaR;
    celula[idisc].Qgini = celula[idisc].QgcamadaR;
    celula[idisc].Qwini = celula[idisc].QwcamadaR;
    celula[idisc].QiniL = celula[idisc].QcamadaL;
    celula[idisc].sWini = celula[idisc].sW;
    celula[idisc].sFini = celula[idisc].sF;
    celula[idisc].vboIni = celula[idisc].vbo;
    celula[idisc].rhoPIni = celula[idisc].rhoP;
    celula[idisc].rhogPIni = celula[idisc].rhogP;
    celula[idisc].rhoPaIni = celula[idisc].rhoPa;
    for (int i = 1; i < ncel; i++) {
        celula[i].Pini = celula[i].Pcamada;
        celula[i].QiniR = celula[i].QcamadaR;
        celula[i].Qfini = celula[i].QfcamadaR;
        celula[i].Qgini = celula[i].QgcamadaR;
        celula[i].Qwini = celula[i].QwcamadaR;
        celula[i].QiniL = celula[i].QcamadaL;
        celula[i].sWini = celula[i].sW;
        celula[i].sFini = celula[i].sF;
        celula[idisc].vboIni = celula[idisc].vbo;
        celula[idisc].rhoPIni = celula[idisc].rhoP;
        celula[idisc].rhogPIni = celula[idisc].rhogP;
        celula[idisc].rhoPaIni = celula[idisc].rhoPa;
    }
}

double PorosRadSimp::transtrans(int perm) {

    int nglob = 0;
    for (int i = 0; i < ncel; i++) {
        celula[i].Pint = Pint;
        celula[i].sWPoc = sWPoc;
    }
    for (int i = 0; i < geom.ncamadas; i++)
        nglob += ncamada[i];
    nglob = 4 * (nglob + 1);
    Vcr<double> vetliv(nglob);
    BandMtx<double> matglob(nglob, 3, 4);
    int konta;
    int idisc;
    double erro = 100.;
    int iterPres = 0;
    while (erro > 1e-5 && iterPres < 20) {
        idisc = 0;
        erro = 0.;
        celula[idisc].transcel(idisc);
        for (int kLin = 0; kLin < 4; kLin++) {
            vetliv[kLin] = celula[idisc].localvet[kLin];
            int ini;
            if (kLin == 0)
                ini = kLin;
            else
                ini = kLin;
            for (int kCol = ini; kCol < 8 + kLin; kCol++) {
                matglob[kLin][kCol - kLin - 3] = celula[idisc].localmat[kLin][kCol];
            }
        }
        konta = 4;
        while (idisc < ncel - 1) {
            idisc++;
            celula[idisc].transcel(idisc);
            for (int kLin = 0; kLin < 4; kLin++) {
                vetliv[kLin + konta] = celula[idisc].localvet[kLin];
                for (int kCol = kLin; kCol < 8; kCol++) {
                    matglob[kLin + konta][kCol - kLin - 3] = celula[idisc].localmat[kLin][kCol];
                }
            }
            konta += 4;
        }
        matglob.GaussElimPP(vetliv);

        idisc = 0;
        erro += fabs(vetliv[0] - celula[idisc].Pcamada);
        celula[idisc].Pcamada = vetliv[0];
        celula[idisc].PcamadaL = vetliv[0];
        celula[idisc].QfcamadaR = 2. * M_PI * vetliv[1];
        celula[idisc].QfcamadaL = celula[idisc].QfcamadaR;
        celula[idisc].QgcamadaR = 2. * M_PI * vetliv[2];
        celula[idisc].QgcamadaL = celula[idisc].QgcamadaR;
        celula[idisc].QwcamadaR = 2. * M_PI * vetliv[3];
        celula[idisc].QwcamadaL = celula[idisc].QwcamadaR;
        celula[idisc].QcamadaR = celula[idisc].QfcamadaR + celula[idisc].QgcamadaR + celula[idisc].QwcamadaR;
        celula[idisc].QcamadaL = celula[idisc].QcamadaR;
        konta = 4;
        for (int i = 1; i < ncel; i++) {
            erro += fabs(vetliv[konta] - celula[i].Pcamada);
            celula[i].Pcamada = vetliv[konta];
            celula[i - 1].PcamadaR = vetliv[konta];
            celula[i].PcamadaL = celula[i - 1].Pcamada;

            celula[i].QfcamadaR = 2. * M_PI * vetliv[konta + 1];
            celula[i].QfcamadaL = celula[i - 1].QfcamadaR;
            celula[i].QgcamadaR = 2. * M_PI * vetliv[konta + 2];
            celula[i].QgcamadaL = celula[i - 1].QgcamadaR;
            celula[i].QwcamadaR = 2. * M_PI * vetliv[konta + 3];
            celula[i].QwcamadaL = celula[i - 1].QwcamadaR;
            celula[i].QcamadaR = celula[i].QfcamadaR + celula[i].QgcamadaR + celula[i].QwcamadaR;
            celula[i].QcamadaL = celula[i - 1].QcamadaR;
            konta += 4;
        }
        //celula[ncel - 1].PcamadaR = celula[ncel - 1].Pcamada;
        celula[ncel - 1].PcamadaR = presRes;
        erro /= ncel;
        iterPres++;
    }

    double tit = flup.FracMassHidra(Pint, tRes);
    double rhogP = flup.MasEspGas(Pint, tRes);
    double rhoP;
    if(tipoModelOleo!=2)rhoP= flup.MasEspLiq(Pint, tRes);
    else rhoP=0.;
    double alf;
    if(tipoModelOleo!=2)alf= 0 * tit + 1 * (tit / rhogP) / ((tit / rhogP) + ((1. - tit) / rhoP));
    else alf=1.;
    double qaIS = vetliv[3];// * celula[0].flup.MasEspAgua(Pint, tRes) / (flup.Denag * 1000.);
    double qfIS;
    if(tipoModelOleo!=2)qfIS = vetliv[1] * (1 - alf);// / flup.BOFunc(Pint, tRes);
    else qfIS = vetliv[1];///flup.MasEspGas(1.0, 20.);
    if (tipoModelOleo!=2 && (fabs(qaIS) + fabs(qfIS)) > 1e-15)
        celula[0].AguaLivreFrac = AguaLivreFrac = fabs(qaIS) / (fabs(qaIS) + fabs(qfIS));
    else if(tipoModelOleo==2)celula[0].AguaLivreFrac = AguaLivreFrac =1.;

    double pAux;
    double qaIS2;
    double qfIS2;
    for (int i = 1; i < ncel; i++) {
        pAux = celula[i].Pcamada;
        double tit;
        if(tipoModelOleo!=2)tit= flup.FracMassHidra(pAux, tRes);
        else tit=1.;
        double rhogP = flup.MasEspGas(pAux, tRes);
        double rhoP;
        if(tipoModelOleo!=2)rhoP= flup.MasEspoleo(pAux, tRes);
        else rhoP=0.;
        double alf;
        if(tipoModelOleo!=2)alf= 0 * tit + 1 * (tit / rhogP) / ((tit / rhogP) + ((1. - tit) / rhoP));
        else alf=1.;
        qaIS2 = celula[i].QwcamadaR;// * celula[i].flup.MasEspAgua(pAux, tRes) / (flup.Denag * 1000.);
        qfIS2 = celula[i].QfcamadaR * (1 - 0.*alf);// / celula[i].flup.BOFunc(pAux, tRes);
        if (tipoModelOleo!=2 && (fabs(qaIS2) + fabs(qfIS2)) > 1e-15) {
            celula[i].AguaLivreFrac = fabs(qaIS2) / (fabs(qaIS2) + fabs(qfIS2));
        }
        else if(tipoModelOleo==2)celula[i].AguaLivreFrac = fabs(qaIS2) / (fabs(qaIS2) + fabs(qfIS2));//celula[i].AguaLivreFrac =1.;
    }
    AguaLivreFrac = celula[2].AguaLivreFrac;

    if(tipoModelOleo!=2){
    	tit = flup.FracMassHidra(celula[0].Pcamada, tRes);
    	rhoP = flup.MasEspoleo(celula[0].Pcamada, tRes);
    	alf = 0 * tit + 1 * (tit / rhogP) / ((tit / rhogP) + ((1. - tit) / rhoP));
    }
    else{
    	tit=1.;
    	rhoP=0.;
    	alf=1.;
    }
    rhogP = flup.MasEspGas(celula[0].Pcamada, tRes);
    fluxIni = 2. * M_PI * 0.5*(vetliv[1]+vetliv[5]) * (1 - alf) * espessuraRes * rhoP;
    fluxIniG = 2. * M_PI * 0.5*(vetliv[1]+vetliv[5]) * alf * espessuraRes * rhogP;
    fluxIniA = 2. * M_PI * 0.5*(vetliv[3]+vetliv[7]) * espessuraRes * celula[0].flup.MasEspAgua(celula[0].Pcamada, tRes);
    konta -= 4;
    if(tipoModelOleo!=2){
    	tit = flup.FracMassHidra(celula[ncel - 1].Pcamada, tRes);
    	rhoP = flup.MasEspoleo(celula[ncel - 1].Pcamada, tRes);
    	alf = 0 * tit + 1 * (tit / rhogP) / ((tit / rhogP) + ((1. - tit) / rhoP));
    }
    else{
    	tit=1.;
    	rhoP=0.;
    	alf=1.;
    }
    rhogP = flup.MasEspGas(celula[ncel - 1].Pcamada, tRes);
    fluxFim = 2. * M_PI * 0.5*(vetliv[konta + 1-4]+vetliv[konta + 1]) * (1 - alf) * espessuraRes * rhoP;
    fluxFimG = 2. * M_PI * 0.5*(vetliv[konta + 1-4]+vetliv[konta + 1]) * alf * espessuraRes * rhogP;
    fluxFimA = 2. * M_PI * 0.5*(vetliv[konta + 3-4]+vetliv[konta + 3]) * espessuraRes *
               celula[0].flup.MasEspAgua(celula[ncel - 1].Pcamada, tRes);

    if (perm == 0 && acessorio == 0) {
        cout << "  erro= " << erro << ";" << " iteracoes= " << iterPres;
        cout << endl;
    }

    return fluxIni;
}

void PorosRadSimp::pseudoTrans(int partida) {

    Pint = pW.val[0];

    sFRes = satFRes[0];

    sWRes = satARes[0];

    sWPoc = AguaLivreFracPoc[0];

    presRes = pRes[0];

    if (partida == 1) {
        for (int i = 0; i < ncel; i++) {
            celula[i].Pint = Pint;
            celula[i].presRes = presRes;
            celula[i].sFRes = sFRes;
            celula[i].sWRes = sWRes;
            celula[i].sWPoc = sWPoc;
        }
    }
    double dpr=(presRes-Pint)/log(raioFim/celula[0].r0);
    celula[0].Pcamada=Pint+dpr*log(celula[1].r0/celula[0].r0);
    for (int i = 1; i < ncel; i++) {
    	celula[i].Pcamada=celula[i-1].Pcamada+dpr*log(celula[i].r0/celula[i-1].r0);
    	if(i==0)celula[i].PcamadaL=celula[i].Pcamada;
    	else celula[i].PcamadaL=celula[i-1].Pcamada;
    	if(i>0)celula[i-1].PcamadaR=celula[i].Pcamada;
    	celula[i].Pini=celula[i].Pcamada;
    }
    celula[ncel-1].PcamadaR=celula[ncel-1].Pcamada;
    erroPermanente = 1000.;
    erroPermanenteSw = 1000.;
    int kontaItera = 0;
    while (((erroPermanente > Pint / 100000.)|| kontaItera < 3)&&kontaItera<100) {

        int ciclo = 0;
        reinicia = 0;
        defineDT(1);
        for (int i = 0; i < ncel; i++) {
            celula[i].dPdT = 0.;
        }
        while (ciclo < 1) {
            for (int i = 0; i < ncel; i++) {
                if (i >= ncel - 1 && celula[ncel - 1].QcamadaR >= 0.) {
                    celula[i].sF = sFRes;
                    celula[i - 1].sFR = sFRes;
                    celula[i].sW = sWRes;
                    celula[i - 1].sWR = sWRes;
                    celula[i].sFR = sFRes;
                    celula[i].sWR = sWRes;
                    celula[i].reiniciaSL = 0;
                    celula[i].reiniciaSW = 0;
                }
                else if (i == ncel - 1 && celula[ncel-1].QcamadaR < 0.) {
                    celula[i].sF = celula[i-1].sF;
                    celula[i].sW = celula[i-1].sW;
                    celula[i].sFR = celula[i-1].sFR;
                    celula[i].sWR = celula[i-1].sWR;
                    celula[i].reiniciaSL = 0;
                    celula[i].reiniciaSW = 0;
                }
                else if (i == 0 && celula[1].QcamadaR < 0.) {
                    celula[i].sF = sFRes;
                    celula[i].sW = sWPoc;
                    celula[i].sFR = sFRes;
                    celula[i].sWR = sWPoc;
                    celula[i].reiniciaSL = 0;
                    celula[i].reiniciaSW = 0;
                } else {
                    celula[i].evoluiSW(reinicia, ciclo, celula[i].dPdT);
                    if (i > 0) {
                        celula[i - 1].sFR = celula[i].sF;
                        celula[i - 1].sWR = celula[i].sW;
                        celula[i].sFL = celula[i - 1].sF;
                        celula[i].sWL = celula[i - 1].sW;
                    } else {
                        celula[i].sFL = celula[i].sF;
                        celula[i].sWL = celula[i].sW;
                    }
                }
            }
            for (int i = 0; i < ncel; i++) {
                if (celula[i].reiniciaSL < 0 || celula[i].reiniciaSW < 0) {
                    reinicia = -1;
                }
                celula[i].reiniciaSW = 0;
            }
            if (reinicia < 0) {
                for (int i = 0; i < ncel; i++) {
                    if (dt > celula[i].dtSW)
                        dt = celula[i].dtSW;
                }
                for (int i = 0; i < ncel; i++) {
                    celula[i].dt = dt;
                    celula[i].dtSF = dt;
                    celula[i].dtSW = dt;
                }
                for (int i = 0; i < ncel; i++) {
                    if (i == ncel - 1 && celula[ncel - 1].QcamadaR >= 0) {
                        celula[i].sF = sFRes;
                        celula[i - 1].sFL = sFRes;
                        celula[i].sW = sWRes;
                        celula[i - 1].sWL = sWRes;
                        celula[i].sFR = celula[i].sF;
                        celula[i].sWR = celula[i].sW;
                        celula[i].reiniciaSL = 0;
                        celula[i].reiniciaSW = 0;
                    }
                    else if (i == ncel - 1 && celula[ncel-1].QcamadaR < 0.) {
                        celula[i].sF = celula[i-1].sF;
                        celula[i].sW = celula[i-1].sW;
                        celula[i].sFR = celula[i-1].sFR;
                        celula[i].sWR = celula[i-1].sWR;
                        celula[i].reiniciaSL = 0;
                        celula[i].reiniciaSW = 0;
                    }
                    else {
                        celula[i].evoluiSW(reinicia, ciclo, celula[i].dPdT);
                        if (i > 0) {
                            celula[i - 1].sFR = celula[i].sF;
                            celula[i - 1].sWR = celula[i].sW;
                            celula[i].sFL = celula[i - 1].sF;
                            celula[i].sWL = celula[i - 1].sW;
                        } else {
                            celula[i].sFL = celula[i].sF;
                            celula[i].sWL = celula[i].sW;
                        }
                    }
                }
                reinicia = 0;
            }
            transtrans(1);
            AguaLivreFrac = celula[0].AguaLivreFrac;
            dVazdPw();
            if (flashCompleto == 2) {
                for (int i = 0; i < ncel; i++) {
                    if (celula[i].flup.dCalculatedBeta < 0. || celula[i].flup.dCalculatedBeta > 1.)
                        celula[i].flup.atualizaPropComp(celula[i].Pcamada, tRes, -1, NULL, NULL, 0);
                    else
                        celula[i].flup.atualizaPropComp(celula[i].Pcamada, tRes, celula[i].flup.dCalculatedBeta,
                                                        celula[i].flup.oCalculatedLiqComposition,
                                                        celula[i].flup.oCalculatedVapComposition, 0);
                }
            }
            //for (int i = 0; i < ncel; i++)celula[i].dPdT = (celula[i].Pcamada-celula[i].Pini)/dt;
            ciclo++;
        }
        erroPermanente = 0.;
        erroPermanenteSw = 0.;
        for (int i = 0; i < ncel; i++) {
            erroPermanente += fabs(celula[i].Pcamada - celula[i].Pini);
            erroPermanenteSw += fabs(celula[i].sW - celula[i].sWini);
        }
        erroPermanente /= ncel;
        erroPermanenteSw /= ncel;
        atualizaIni();
        kontaItera++;
    }

    for(int i=0;i<ncel;i++){
        double hol = 1 - celula[i].alf;
        //double bet = celula[i].AguaLivreFrac;
        double bet = celula[i].sW-celula[i].satConata;
        double bsw = celula[i].flup.FracAguaInSitu(celula[i].Pcamada, tRes);
        double rhog = celula[i].flup.MasEspGas(celula[i].Pcamada, tRes);
        double rhogST = celula[i].flup.Deng * 1.225;
        double rs = celula[i].flup.RS(celula[i].Pcamada, tRes);
        double bo = celula[i].flup.BOFunc(celula[i].Pcamada, tRes, rs);
        rs*= (6.29 / 35.31467);
        // o valor de volume de leve sera atualizado neste ponto,
        // seguindo o equacionamento mostrado em relatorio, nao e relevante para o permanente, mas
        // deve ser calculado, pois sera utilizado como entrada no transiente
        celula[i].VolLeveST = (((1 - hol) * rhog / rhogST) + hol * (1 - bet) * (1. - bsw) * rs / bo);
        if (celula[i].VolLeveST < 1e-15)
            celula[i].VolLeveST = 0.;

        celula[i].VolPesaST = (1. -  celula[i].alf) * (1 - celula[i].AguaLivreFrac) * (1. - celula[i].flup.BSW) /
        		celula[i].flup.BOFunc(celula[i].Pcamada, tRes);
        celula[i].VolAguaST = (1. - celula[i].alf) * (1 - celula[i].AguaLivreFrac) * celula[i].flup.BSW;
    }

    FullMtx<double> matrizsaida(nglobal, 11);
    matrizsaida = perfil();
    ostringstream saida;
   // saida << pathPrefixoArqSaida << "PerfisPocoRadial" << "-" << kontaTempoImp
    saida << pathPrefixoArqSaida << "PerfisPocoRadial" << "-" << (*vg1dSP).tempo
              << "-" << posicMarlim << ".dat";
    string tmp = saida.str();
    ofstream escreveIni(tmp.c_str(), ios_base::out);
    escreveIni << "tempo = " << (*vg1dSP).tempo << endl;
    escreveIni << " raio (m) ;" << " raio (pol.) ;" << " pressao (kgf/cm2) ;" << " vazao total (m3/d) ;" << " vazao de fluido principal (m3/d) ;" << " vazao de gas (sm3/d) ;" << " vazao de agua (m3/d) ;" << "saturacao de liquido (-) ;" << " saturacao de agua (-) ;" << " fracao volumetrica de gas homogeneo (-) ;"
                   << " AguaLivreFrac (-) ;" << endl;
    escreveIni << matrizsaida;
    escreveIni.close();
}

void PorosRadSimp::pseudoTrans2(int partida) {

    Pint = pW.val[0];

    sFRes = satFRes[0];

    sWRes = satARes[0];

    sWPoc = AguaLivreFracPoc[0];

    presRes = pRes[0];

    if (partida == 1) {
        for (int i = 0; i < ncel; i++) {
            celula[i].Pint = Pint;
            celula[i].presRes = presRes;
            celula[i].sFRes = sFRes;
            celula[i].sWRes = sWRes;
            celula[i].sWPoc = sWPoc;
        }
    }
    erroPermanente = 1000.;
    double erroPermanenteSW = 1000.;
    int kontaItera = 0;
    while ((erroPermanente > Pint / 10000. || erroPermanenteSW > (1. / 100.)) || kontaItera < 3) {

        int ciclo = 0;
        reinicia = 0;
        defineDT(1);
        for (int i = 0; i < ncel; i++) {
            celula[i].dPdT = 0.;
        }
        while (ciclo < 1) {
            for (int i = 0; i < ncel; i++) {
                if (i >= ncel - 1 && celula[ncel - 2].QcamadaL > 0.) {
                    celula[i].sF = sFRes;
                    celula[i - 1].sFR = sFRes;
                    celula[i].sW = sWRes;
                    celula[i - 1].sWR = sWRes;
                    celula[i].sFR = sFRes;
                    celula[i].sWR = sWRes;
                    celula[i].reiniciaSL = 0;
                    celula[i].reiniciaSW = 0;
                } else if (i == 0 && celula[1].QcamadaR < 0.) {
                    celula[i].sF = sFRes;
                    celula[i].sW = sWPoc;
                    celula[i].sFR = sFRes;
                    celula[i].sWR = sWPoc;
                    celula[i].reiniciaSL = 0;
                    celula[i].reiniciaSW = 0;
                } else {
                    celula[i].evoluiSW(reinicia, ciclo, celula[i].dPdT);
                    if (i > 0) {
                        celula[i - 1].sFR = celula[i].sF;
                        celula[i - 1].sWR = celula[i].sW;
                        celula[i].sFL = celula[i - 1].sF;
                        celula[i].sWL = celula[i - 1].sW;
                    } else {
                        celula[i].sFL = celula[i].sF;
                        celula[i].sWL = celula[i].sW;
                    }
                }
            }
            for (int i = 0; i < ncel; i++) {
                if (celula[i].reiniciaSL < 0 || celula[i].reiniciaSW < 0) {
                    reinicia = -1;
                }
                celula[i].reiniciaSW = 0;
            }
            if (reinicia < 0) {
                for (int i = 0; i < ncel; i++) {
                    if (dt > celula[i].dtSW)
                        dt = celula[i].dtSW;
                }
                for (int i = 0; i < ncel; i++) {
                    celula[i].dt = dt;
                    celula[i].dtSF = dt;
                    celula[i].dtSW = dt;
                }
                for (int i = 0; i < ncel; i++) {
                    if (i == ncel - 1) {
                        celula[i].sF = sFRes;
                        celula[i - 1].sFL = sFRes;
                        celula[i].sW = sWRes;
                        celula[i - 1].sWL = sWRes;
                        celula[i].sFR = celula[i].sF;
                        celula[i].sWR = celula[i].sW;
                        celula[i].reiniciaSL = 0;
                        celula[i].reiniciaSW = 0;
                    } else {
                        celula[i].evoluiSW(reinicia, ciclo, celula[i].dPdT);
                        if (i > 0) {
                            celula[i - 1].sFR = celula[i].sF;
                            celula[i - 1].sWR = celula[i].sW;
                            celula[i].sFL = celula[i - 1].sF;
                            celula[i].sWL = celula[i - 1].sW;
                        } else {
                            celula[i].sFL = celula[i].sF;
                            celula[i].sWL = celula[i].sW;
                        }
                    }
                }
                reinicia = 0;
            }
            transtrans(1);
            AguaLivreFrac = celula[0].AguaLivreFrac;
            dVazdPw();
            if (flashCompleto == 2) {
                for (int i = 0; i < ncel; i++) {
                    if (celula[i].flup.dCalculatedBeta < 0. || celula[i].flup.dCalculatedBeta > 1.)
                        celula[i].flup.atualizaPropComp(celula[i].Pcamada, tRes, -1, NULL, NULL, 0);
                    else
                        celula[i].flup.atualizaPropComp(celula[i].Pcamada, tRes, celula[i].flup.dCalculatedBeta,
                                                        celula[i].flup.oCalculatedLiqComposition,
                                                        celula[i].flup.oCalculatedVapComposition, 0);
                }
            }
            ciclo++;
        }
        erroPermanente = 0.;
        erroPermanenteSW = 0.;
        double erroTemp = 0;
        for (int i = 0; i < ncel; i++) {
            erroPermanente += fabs(celula[i].Pcamada - celula[i].Pini);
        }
        for (int i = 2; i < ncel - 1; i++) {
            erroTemp = fabs(celula[i].AguaLivreFrac - celula[ncel - 2].AguaLivreFrac);
            if (erroTemp > erroPermanenteSW)
                erroPermanenteSW = erroTemp;
        }
        erroPermanente /= ncel;
        atualizaIni();
        kontaItera++;
    }
}

void PorosRadSimp::dVazdPw() {

    int nglob = 0;
    for (int i = 0; i < geom.ncamadas; i++)
        nglob += ncamada[i];
    nglob = 4 * (nglob + 1);
    Vcr<double> vetliv(nglob);
    BandMtx<double> matglob(nglob, 3, 4);
    int konta;
    int idisc;
    double DPint = 0.01 * Pint;
    Pint += DPint;
    idisc = 0;
    celula[idisc].transcel(idisc);
    for (int kLin = 0; kLin < 4; kLin++) {
        vetliv[kLin] = celula[idisc].localvet[kLin];
        int ini;
        if (kLin == 0)
            ini = kLin;
        else
            ini = kLin;
        for (int kCol = ini; kCol < 8 + kLin; kCol++) {
            matglob[kLin][kCol - kLin - 3] = celula[idisc].localmat[kLin][kCol];
        }
    }
    konta = 4;
    while (idisc < ncel - 1) {
        idisc++;
        celula[idisc].transcel(idisc);
        for (int kLin = 0; kLin < 4; kLin++) {
            vetliv[kLin + konta] = celula[idisc].localvet[kLin];
            for (int kCol = kLin; kCol < 8; kCol++) {
                matglob[kLin + konta][kCol - kLin - 3] = celula[idisc].localmat[kLin][kCol];
            }
        }
        konta += 4;
    }
    matglob.GaussElimPP(vetliv);

    Pint -= DPint;
    double tit = flup.FracMassHidra(Pint + DPint, tRes);
    double rhogP = flup.MasEspGas(Pint + DPint, tRes);
    double rhoP = flup.MasEspoleo(Pint + DPint, tRes);
    double alf = 0 * tit + 1 * (tit / rhogP) / ((tit / rhogP) + ((1. - tit) / rhoP));
    DfluxIni = (2. * M_PI * vetliv[1] * (1 - alf) * rhoP * espessuraRes -
                fluxIni) /
               DPint;
    DfluxIniG = (2. * M_PI * vetliv[1] * alf * rhogP * espessuraRes -
                 fluxIniG) /
                DPint;
    DfluxIniA = (2. * M_PI * vetliv[3] * celula[0].flup.MasEspAgua(Pint + DPint, tRes) * espessuraRes -
                 fluxIniA) /
                DPint;
}

void PorosRadSimp::solveTrans() {
    defineDT();
    int ind = 0;
    double raz;
    double inf;
    double sup;

    indrazPW(ind, raz);
    inf = pW.val[ind];
    if (ind < pW.nserie - 1) {
        sup = pW.val[ind + 1];
        Pint = (inf * raz + (1 - raz) * sup);
    } else
        Pint = pW.val[ind];

    indraz(ind, raz, tempoSatFRes, nsatFRes);
    inf = satFRes[ind];
    if (ind < nsatFRes - 1) {
        sup = satFRes[ind + 1];
        sFRes = (inf * raz + (1 - raz) * sup);
    } else
        sFRes = satFRes[ind];

    indraz(ind, raz, tempoSatARes, nsatARes);
    inf = satARes[ind];
    if (ind < nsatARes - 1) {
        sup = satARes[ind + 1];
        sWRes = (inf * raz + (1 - raz) * sup);
    } else
        sWRes = satARes[ind];

    indraz(ind, raz, tempoAguaLivreFracPoc, nAguaLivreFracPoc);
    inf = AguaLivreFracPoc[ind];
    if (ind < nAguaLivreFracPoc - 1) {
        sup = AguaLivreFracPoc[ind + 1];
        sWPoc = (inf * raz + (1 - raz) * sup);
    } else
        sWPoc = AguaLivreFracPoc[ind];

    indraz(ind, raz, tempoPRes, nPRes);
    inf = pRes[ind];
    if (ind < nPRes - 1) {
        sup = pRes[ind + 1];
        presRes = (inf * raz + (1 - raz) * sup);
    } else
        presRes = pRes[ind];

    for (int i = 0; i < ncel; i++) {
        celula[i].Pint = Pint;
        celula[i].presRes = presRes;
        celula[i].sFRes = sFRes;
        celula[i].sWRes = sWRes;
        celula[i].sWPoc = sWPoc;
    }

    int ciclo = 0;
    reinicia = 0;
    for (int i = 0; i < ncel; i++) {
        celula[i].dPdT = 0.;
    }
    while (ciclo < 1) {
        for (int i = 0; i < ncel; i++) {
            if (i >= ncel - 1 && celula[ncel - 1].QcamadaR >= 0.) {
                celula[i].sF = sFRes;
                celula[i - 1].sFR = sFRes;
                celula[i].sW = sWRes;
                celula[i - 1].sWR = sWRes;
                celula[i].sFR = sFRes;
                celula[i].sWR = sWRes;
                celula[i].reiniciaSL = 0;
                celula[i].reiniciaSW = 0;
            }
            else if (i == ncel - 1 && celula[ncel-1].QcamadaR < 0.) {
                celula[i].sF = celula[i-1].sF;
                celula[i].sW = celula[i-1].sW;
                celula[i].sFR = celula[i-1].sFR;
                celula[i].sWR = celula[i-1].sWR;
                celula[i].reiniciaSL = 0;
                celula[i].reiniciaSW = 0;
            }
            else if (i == 0 && celula[1].QcamadaR < 0.) {
                celula[i].sF = sFRes;
                celula[i].sW = sWPoc;
                celula[i].sFR = sFRes;
                celula[i].sWR = sWPoc;
                celula[i].reiniciaSL = 0;
                celula[i].reiniciaSW = 0;
            }
            else {
                celula[i].evoluiSW(reinicia, ciclo, celula[i].dPdT);
                if (i > 0) {
                    celula[i - 1].sFR = celula[i].sF;
                    celula[i - 1].sWR = celula[i].sW;
                    celula[i].sFL = celula[i - 1].sF;
                    celula[i].sWL = celula[i - 1].sW;
                } else {
                    celula[i].sFL = celula[i].sF;
                    celula[i].sWL = celula[i].sW;
                }
            }
        }
        for (int i = 0; i < ncel; i++) {
            if (celula[i].reiniciaSL < 0 || celula[i].reiniciaSW < 0) {
                reinicia = -1;
            }
            celula[i].reiniciaSW = 0;
        }
        if (reinicia < 0) {
            for (int i = 0; i < ncel; i++) {
                if (dt > celula[i].dtSW)
                    dt = celula[i].dtSW;
            }
            for (int i = 0; i < ncel; i++) {
                celula[i].dt = dt;
                celula[i].dtSF = dt;
                celula[i].dtSW = dt;
            }
            for (int i = 0; i < ncel; i++) {
                if (i == ncel - 1 && celula[ncel - 1].QcamadaR >= 0) {
                    celula[i].sF = sFRes;
                    celula[i - 1].sFL = sFRes;
                    celula[i].sW = sWRes;
                    celula[i - 1].sWL = sWRes;
                    celula[i].sFR = celula[i].sF;
                    celula[i].sWR = celula[i].sW;
                    celula[i].reiniciaSL = 0;
                    celula[i].reiniciaSW = 0;
                }
                else if (i == ncel - 1 && celula[ncel-1].QcamadaR < 0.) {
                    celula[i].sF = celula[i-1].sF;
                    celula[i].sW = celula[i-1].sW;
                    celula[i].sFR = celula[i-1].sFR;
                    celula[i].sWR = celula[i-1].sWR;
                    celula[i].reiniciaSL = 0;
                    celula[i].reiniciaSW = 0;
                }
                else {
                    celula[i].evoluiSW(reinicia, ciclo, celula[i].dPdT);
                    if (i > 0) {
                        celula[i - 1].sFR = celula[i].sF;
                        celula[i - 1].sWR = celula[i].sW;
                        celula[i].sFL = celula[i - 1].sF;
                        celula[i].sWL = celula[i - 1].sW;
                    } else {
                        celula[i].sFL = celula[i].sF;
                        celula[i].sWL = celula[i].sW;
                    }
                }
            }
            reinicia = 0;
        }
        transtrans();
        dVazdPw();
        if (flashCompleto == 2) {
            for (int i = 0; i < ncel; i++) {
                if (celula[i].flup.dCalculatedBeta < 0. || celula[i].flup.dCalculatedBeta > 1.)
                    celula[i].flup.atualizaPropComp(celula[i].Pcamada, tRes, -1, NULL, NULL, 0);
                else
                    celula[i].flup.atualizaPropComp(celula[i].Pcamada, tRes, celula[i].flup.dCalculatedBeta,
                                                    celula[i].flup.oCalculatedLiqComposition,
                                                    celula[i].flup.oCalculatedVapComposition, 0);
            }
        }
        ciclo++;
    }
    atualizaIni();

    if(tipoModelOleo!=2){
    	double rhoP0 = flup.MasEspoleo(Pint, tRes);
    	double rhoP1 = flup.MasEspoleo(celula[ncel - 1].Pcamada, tRes);
    	double bo0=flup.BOFunc(Pint, tRes);

    	cout << "Tempo= " << (*vg1dSP).tempo<< "  vazao= " <<  fluxIni*86400./(rhoP0)<<";"<<
			  "  vazao2= " <<  fluxFim*86400./rhoP1<<";";
    	cout << endl;
    	cout << "  pW= "<<Pint<< "  IP= "<<  ip<<";";
    	cout << endl;
    }
    else{
    	double rhogP0 = flup.MasEspGas(Pint, tRes);
    	double rhogP1 = flup.MasEspGas(celula[ncel - 1].Pcamada, tRes);

    	cout << "Tempo= " << (*vg1dSP).tempo<< "  vazao= " <<  fluxIni*86400./(rhogP0)<<";"<<
			  "  vazao2= " <<  fluxFimG*86400./rhogP1<<";";
    	cout << endl;
    	cout << "  pW= "<<Pint<< "  IP= "<<  ip<<";";
    	cout << endl;
    }

    if (temp.tempoImp[kontaTempoImp] >= (*vg1dSP).tempo - dt && temp.tempoImp[kontaTempoImp] <= (*vg1dSP).tempo) {
        FullMtx<double> matrizsaida(nglobal, 11);
        matrizsaida = perfil();
        ostringstream saida;
        // saida << pathPrefixoArqSaida << "PerfisPocoRadial" << "-" << kontaTempoImp
        saida << pathPrefixoArqSaida << "PerfisPocoRadial" << "-" << (*vg1dSP).tempo
              << "-" << posicMarlim << ".dat";
        string tmp = saida.str();
        ofstream escreveIni(tmp.c_str(), ios_base::out);
        escreveIni << "tempo = " << (*vg1dSP).tempo << endl;
        escreveIni << " raio (m) ;" << " raio (pol.) ;" << " pressao (kgf/cm2) ;" << " vazao total (m3/d) ;" << " vazao de fluido principal (m3/d) ;" << " vazao de gas (m3/d) ;" << " vazao de agua (m3/d) ;" << "saturacao de liquido (-) ;" << " saturacao de agua (-) ;" << " fracao volumetrica de gas homogeneo (-) ;"
                   << " AguaLivreFrac (-) ;" <<" Massa específica Líquido (kg/m3) ;"<<" Massa específica Gás (kg/m3) ;"
				   <<" Vazão Mássica Líquido (kg/d) ;"<<" Vazão Mássica Gás (m3/d) ;"<< " Vazão Mássica Água (kg/d) ;"<< endl;
        escreveIni << matrizsaida;
        escreveIni.close();
        kontaTempoImp++;
    }

    (*vg1dSP).tempo += dt;
}

void PorosRadSimp::avancoSW(double Ndt) {

    dt = Ndt;
    for (int i = 0; i < ncel; i++) {
        celula[i].dt = dt;
        celula[i].dtSF = dt;
        celula[i].dtSW = dt;
    }
    int ind = 0.;
    double raz;
    double inf;
    double sup;

    //if()
    indraz(ind, raz, tempoSatFRes, nsatFRes);
    inf = satFRes[ind];
    if (ind < nsatFRes - 1) {
        sup = satFRes[ind + 1];
        sFRes = (inf * raz + (1 - raz) * sup);
    } else
        sFRes = satFRes[ind];

    indraz(ind, raz, tempoSatARes, nsatARes);
    inf = satARes[ind];
    if (ind < nsatARes - 1) {
        sup = satARes[ind + 1];
        sWRes = (inf * raz + (1 - raz) * sup);
    } else
        sWRes = satARes[ind];

    indraz(ind, raz, tempoPRes, nPRes);
    inf = pRes[ind];
    if (ind < nPRes - 1) {
        sup = pRes[ind + 1];
        presRes = (inf * raz + (1 - raz) * sup);
    } else
        presRes = pRes[ind];

    for (int i = 0; i < ncel; i++) {
        celula[i].Pint = Pint;
        celula[i].presRes = presRes;
        celula[i].sFRes = sFRes;
        celula[i].sWRes = sWRes;
        celula[i].sWPoc = sWPoc;
    }

    int ciclo = 0;
    reinicia = 0;
    for (int i = 0; i < ncel; i++) {
        celula[i].dPdT = 0.;
        celula[i].dPdT = (celula[i].Pcamada-celula[i].Pini)/dt;
    }
    for (int i = 0; i < ncel; i++) {
        /*if (i >= ncel - 1 && celula[ncel - 2].QcamadaL > 0.) {
            celula[i].sF = sFRes;
            celula[i - 1].sFR = sFRes;
            celula[i].sW = sWRes;
            celula[i - 1].sWR = sWRes;
            celula[i].sFR = sFRes;
            celula[i].sWR = sWRes;
            celula[i].reiniciaSL = 0;
            celula[i].reiniciaSW = 0;
        } else if (i == 0 && celula[1].QcamadaR < 0.) {
            celula[i].sF = sFRes;
            celula[i].sW = sWPoc;
            celula[i].sFR = sFRes;
            celula[i].sWR = sWPoc;
            celula[i].reiniciaSL = 0;
            celula[i].reiniciaSW = 0;
        } else {
            celula[i].evoluiSW(reinicia, ciclo, celula[i].dPdT);
            if (i > 0) {
                celula[i - 1].sFR = celula[i].sF;
                celula[i - 1].sWR = celula[i].sW;
                celula[i].sFL = celula[i - 1].sF;
                celula[i].sWL = celula[i - 1].sW;
            } else {
                celula[i].sFL = celula[i].sF;
                celula[i].sWL = celula[i].sW;
            }
        }*/
        if (i >= ncel - 1 && celula[ncel - 1].QcamadaR >= 0.) {
            celula[i].sF = sFRes;
            celula[i - 1].sFR = sFRes;
            celula[i].sW = sWRes;
            celula[i - 1].sWR = sWRes;
            celula[i].sFR = sFRes;
            celula[i].sWR = sWRes;
            celula[i].reiniciaSL = 0;
            celula[i].reiniciaSW = 0;
        }
        else if (i == ncel - 1 && celula[ncel-1].QcamadaR < 0.) {
            celula[i].sF = celula[i-1].sF;
            celula[i].sW = celula[i-1].sW;
            celula[i].sFR = celula[i-1].sFR;
            celula[i].sWR = celula[i-1].sWR;
            celula[i].reiniciaSL = 0;
            celula[i].reiniciaSW = 0;
        }
        else if (i == 0 && celula[1].QcamadaR < 0.) {
            celula[i].sF = sFRes;
            celula[i].sW = sWPoc;
            celula[i].sFR = sFRes;
            celula[i].sWR = sWPoc;
            celula[i].reiniciaSL = 0;
            celula[i].reiniciaSW = 0;
        }
        else {
            celula[i].evoluiSW(reinicia, ciclo, celula[i].dPdT);
            if (i > 0) {
                celula[i - 1].sFR = celula[i].sF;
                celula[i - 1].sWR = celula[i].sW;
                celula[i].sFL = celula[i - 1].sF;
                celula[i].sWL = celula[i - 1].sW;
            } else {
                celula[i].sFL = celula[i].sF;
                celula[i].sWL = celula[i].sW;
            }
        }
    }
    for (int i = 0; i < ncel; i++) {
        if (celula[i].reiniciaSL < 0 || celula[i].reiniciaSW < 0) {
            reinicia = -1;
        }
        celula[i].reiniciaSW = 0;
    }
}

void PorosRadSimp::reavaliaDT(double &Ndt) {

    dt = Ndt;
    for (int i = 0; i < ncel; i++) {
        if (dt > celula[i].dtSW)
            dt = celula[i].dtSW;
    }
    Ndt = dt;
}

void PorosRadSimp::reiniciaEvoluiSW(double Ndt) {
    dt = Ndt;
    for (int i = 0; i < ncel; i++) {
        celula[i].dt = dt;
        celula[i].dtSF = dt;
        celula[i].dtSW = dt;
    }
}

void PorosRadSimp::avancoSWcorrec() {
    int ciclo = 0;
    for (int i = 0; i < ncel; i++) {

        if (i == ncel - 1) {
            celula[i].sF = sFRes;
            celula[i - 1].sFL = sFRes;
            celula[i].sW = sWRes;
            celula[i - 1].sWL = sWRes;
            celula[i].sFR = celula[i].sF;
            celula[i].sWR = celula[i].sW;
            celula[i].reiniciaSL = 0;
            celula[i].reiniciaSW = 0;
        } else {
            celula[i].evoluiSW(reinicia, ciclo, celula[i].dPdT);
            if (i > 0) {
                celula[i - 1].sFR = celula[i].sF;
                celula[i - 1].sWR = celula[i].sW;
                celula[i].sFL = celula[i - 1].sF;
                celula[i].sWL = celula[i - 1].sW;
            } else {
                celula[i].sFL = celula[i].sF;
                celula[i].sWL = celula[i].sW;
            }
        }
    }
    reinicia = 0;
}

void PorosRadSimp::avancoPressao() {
	armazenaP();
    transtrans();
    armazenaF();
    AguaLivreFrac = celula[2].AguaLivreFrac;
    feiticoDoTempo();
    dVazdPw();
    deVoltaParaOFuturo();
    if (flashCompleto == 2) {
        for (int i = 0; i < ncel; i++) {
            if (celula[i].flup.dCalculatedBeta < 0. || celula[i].flup.dCalculatedBeta > 1.)
                celula[i].flup.atualizaPropComp(celula[i].Pcamada, tRes, -1, NULL, NULL, 0);
            else
                celula[i].flup.atualizaPropComp(celula[i].Pcamada, tRes, celula[i].flup.dCalculatedBeta,
                                                celula[i].flup.oCalculatedLiqComposition,
                                                celula[i].flup.oCalculatedVapComposition, 0);
        }
    }
    atualizaIni();
    (*vg1dSP).tempo = (*vg1dSP).lixo5;

    if (temp.tempoImp[kontaTempoImp] >= (*vg1dSP).tempo - dt && temp.tempoImp[kontaTempoImp] <= (*vg1dSP).tempo+dt) {
        FullMtx<double> matrizsaida(nglobal, 17);
        matrizsaida = perfil();
        ostringstream saida;
        // saida << pathPrefixoArqSaida << "PerfisPocoRadial" << "-" << kontaTempoImp
        saida << pathPrefixoArqSaida << "PerfisPocoRadial" << "-" << (*vg1dSP).tempo
              << "-" << posicMarlim << ".dat";
        string tmp = saida.str();
        ofstream escreveIni(tmp.c_str(), ios_base::out);
        escreveIni << "tempo = " << (*vg1dSP).tempo << endl;
        escreveIni << " raio (m) ;" << " raio (pol.) ;" << " pressao (kgf/cm2) ;" << " vazao total (m3/d) ;" << " vazao de oleo (m3/d) ;" << " vazao de gas (m3/d) ;" << " vazao de agua (m3/d) ;" << "saturacao de liquido (-) ;" << " saturacao de agua (-) ;" << " fracao volumetrica de gas homogeneo (-) ;"
                   << " AguaLivreFrac (-) ;" << endl;
        escreveIni << matrizsaida;
        escreveIni.close();
        kontaTempoImp++;
    }
}

void PorosRadSimp::FeiticoDoTempo() {
    for (int i = 0; i < ncel; i++)
        celula[i].FeiticoDoTempo();
    celula[0].PcamadaL = celula[0].Pcamada;
    celula[0].sFL = celula[0].sF;
    celula[0].sWL = celula[0].sW;
    celula[0].QwcamadaL = celula[0].QwcamadaR;
    celula[0].QfcamadaL = celula[0].QfcamadaR;
    celula[0].QgcamadaL = celula[0].QgcamadaR;
    for (int i = 1; i < ncel; i++) {
        celula[i].PcamadaL = celula[i - 1].Pcamada;
        celula[i - 1].PcamadaR = celula[i].Pcamada;
        celula[i].sFL = celula[i - 1].sF;
        celula[i].sWL = celula[i - 1].sW;
        celula[i - 1].sFR = celula[i].sF;
        celula[i - 1].sWR = celula[i].sW;
        celula[i].QwcamadaL = celula[i - 1].QwcamadaR;
        celula[i].QfcamadaL = celula[i - 1].QfcamadaR;
        celula[i].QgcamadaL = celula[i - 1].QgcamadaR;
    }
    celula[ncel - 1].PcamadaR = celula[ncel - 1].Pcamada;
    celula[ncel - 1].sFR = celula[ncel - 1].sF;
    celula[ncel - 1].sWR = celula[ncel - 1].sW;
}

void PorosRadSimp::FeiticoDoTempoPQ() {
    for (int i = 0; i < ncel; i++)
        celula[i].FeiticoDoTempoPQ();
    celula[0].PcamadaL = celula[0].Pcamada;
    celula[0].QwcamadaL = celula[0].QwcamadaR;
    celula[0].QfcamadaL = celula[0].QfcamadaR;
    celula[0].QgcamadaL = celula[0].QgcamadaR;
    for (int i = 1; i < ncel; i++) {
        celula[i].PcamadaL = celula[i - 1].Pcamada;
        celula[i - 1].PcamadaR = celula[i].Pcamada;
        celula[i].QwcamadaL = celula[i - 1].QwcamadaR;
        celula[i].QfcamadaL = celula[i - 1].QfcamadaR;
        celula[i].QgcamadaL = celula[i - 1].QgcamadaR;
    }
    celula[ncel - 1].PcamadaR = celula[ncel - 1].Pcamada;
}

void PorosRadSimp::FeiticoDoTempoSW() {

    for (int j = 0; j < ncel; j++) {
        celula[j].sW = celula[j].sWini;
    }
    celula[0].sWL = celula[0].sW;
    for (int j = 1; j < ncel; j++) {
        celula[j].sWL = celula[j - 1].sW;
        celula[j - 1].sWR = celula[j].sW;
    }
    celula[ncel - 1].sWR = celula[ncel - 1].sW;
}

FullMtx<double> PorosRadSimp::perfil() {
    FullMtx<double> matrizsaida(nglobal, 17);
    int konta = 1;
    matrizsaida[0][0] = geom.a / 2.;
    matrizsaida[0][1] = matrizsaida[0][0] * 100. / 2.54;
    int idisc = 0;

    double rhogP = flup.MasEspGas(celula[idisc].Pcamada, tRes);
    double rhoP;
    double tit;
    double alf;
    if(tipoModelOleo!=2){
    	rhoP = flup.MasEspoleo(celula[idisc].Pcamada, tRes);
    	tit = flup.FracMassHidra(celula[idisc].Pcamada, tRes);
    	alf = 0 * tit + 1 * (tit / rhogP) / ((tit / rhogP) + ((1. - tit) / rhoP));
    }
    else{
    	rhoP = 0.;
    	tit = 1.;
    	alf = 1.;
    }
    //matrizsaida[0][2] = celula[idisc].Pcamada;
    matrizsaida[0][2] = celula[idisc].Pint;
    matrizsaida[0][3] = 0.5*(celula[idisc].QcamadaL+celula[idisc].QcamadaR) * 86400 * espessuraRes;
    matrizsaida[0][4] = 0.5*(celula[idisc].QfcamadaL+celula[idisc].QfcamadaR) * (1 - alf) * 86400 * espessuraRes;
    matrizsaida[0][5] = 0.5*(celula[idisc].QfcamadaL+celula[idisc].QfcamadaR) * alf * 86400 * espessuraRes;
    matrizsaida[0][6] = 0.5*(celula[idisc].QwcamadaR+celula[idisc].QwcamadaL) * 86400 * espessuraRes;
    matrizsaida[0][7] = celula[idisc].sF;
    matrizsaida[0][8] = celula[idisc].sW;
    matrizsaida[0][9] = alf;
    matrizsaida[0][10] = celula[idisc].AguaLivreFrac;
    matrizsaida[0][11] = rhoP;
    matrizsaida[0][12] = rhogP;
    matrizsaida[0][13] = rhoP*matrizsaida[0][4];
    matrizsaida[0][14] = rhogP*matrizsaida[0][5];
    matrizsaida[0][15] = fluc.MasEspFlu(Pint, tRes)*matrizsaida[0][6];
    for (int i = 0; i < geom.ncamadas; i++) {
        for (int j = 1; j <= ncamada[i]; j++) {
            idisc++;
            if (i > 0)
                matrizsaida[konta][0] = geom.diamC[i - 1] / 2. + (j)*drcamada[i];
            else
                matrizsaida[konta][0] = geom.a / 2. + (j)*drcamada[i];
            matrizsaida[konta][1] = matrizsaida[konta][0] * 100. / 2.54;
            matrizsaida[konta][2] = celula[idisc].Pcamada;
            matrizsaida[konta][3] = 0.5*(celula[idisc].QcamadaL+celula[idisc].QcamadaR) * 86400 * espessuraRes;
            matrizsaida[konta][4] = 0.5*(celula[idisc].QfcamadaL+celula[idisc].QfcamadaR) * (1 - celula[idisc].alf) * 86400 * espessuraRes;
            matrizsaida[konta][5] = 0.5*(celula[idisc].QfcamadaL+celula[idisc].QfcamadaR) * celula[idisc].alf * 86400 * espessuraRes;
            matrizsaida[konta][6] = 0.5*(celula[idisc].QwcamadaR+celula[idisc].QwcamadaL) * 86400 * espessuraRes;
            matrizsaida[konta][7] = celula[idisc].sF;
            if (idisc > 0 && idisc < ncel - 1)
                matrizsaida[konta][8] = celula[idisc].sW;
            else if (idisc == 0) {
                if (celula[idisc + 1].QcamadaR > 0)
                    matrizsaida[konta][8] = celula[idisc + 1].sW;
                else
                    matrizsaida[konta][8] = celula[idisc].sW;
            } else {
                if (celula[idisc - 1].QcamadaR < 0)
                    matrizsaida[konta][8] = celula[idisc - 1].sW;
                else
                    matrizsaida[konta][8] = celula[idisc].sW;
            }
            matrizsaida[konta][9] = celula[idisc].alf;
            matrizsaida[konta][10] = celula[idisc].AguaLivreFrac;
            rhogP = flup.MasEspGas(celula[idisc].Pcamada, tRes);
            if(tipoModelOleo!=2){
            	rhoP = flup.MasEspoleo(celula[idisc].Pcamada, tRes);
            }
            else{
            	rhoP = 0.;
            }
            matrizsaida[konta][11] = rhoP;
            matrizsaida[konta][12] = rhogP;
            matrizsaida[konta][13] = rhoP*matrizsaida[konta][4];
            matrizsaida[konta][14] = rhogP*matrizsaida[konta][5];
            matrizsaida[konta][15] = fluc.MasEspFlu(Pint, tRes)*matrizsaida[konta][6];
            konta += 1;
        }
    }
    return matrizsaida;
}
