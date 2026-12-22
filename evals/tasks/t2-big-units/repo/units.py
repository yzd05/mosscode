import math

PRECISION = 9

FACTOR_M_TO_KM = 0.001
FACTOR_M_TO_CM = 100.0
FACTOR_M_TO_MM = 1000.0
FACTOR_M_TO_FT = 3.280839895013123
FACTOR_M_TO_INCH = 39.37007874015748
FACTOR_M_TO_YD = 1.0936132983377078
FACTOR_M_TO_MI = 0.0006213711922373339
FACTOR_KM_TO_M = 1000.0
FACTOR_KM_TO_CM = 100000.0
FACTOR_KM_TO_MM = 1000000.0
FACTOR_KM_TO_FT = 3280.839895013123
FACTOR_KM_TO_INCH = 39370.078740157485
FACTOR_KM_TO_YD = 1093.6132983377079
FACTOR_KM_TO_MI = 0.621371192237334
FACTOR_CM_TO_M = 0.01
FACTOR_CM_TO_KM = 1e-05
FACTOR_CM_TO_MM = 10.0
FACTOR_CM_TO_FT = 0.03280839895013123
FACTOR_CM_TO_INCH = 0.3937007874015748
FACTOR_CM_TO_YD = 0.010936132983377079
FACTOR_CM_TO_MI = 6.213711922373339e-06
FACTOR_MM_TO_M = 0.001
FACTOR_MM_TO_KM = 1e-06
FACTOR_MM_TO_CM = 0.1
FACTOR_MM_TO_FT = 0.0032808398950131233
FACTOR_MM_TO_INCH = 0.03937007874015748
FACTOR_MM_TO_YD = 0.0010936132983377078
FACTOR_MM_TO_MI = 6.21371192237334e-07
FACTOR_FT_TO_M = 0.3048
FACTOR_FT_TO_KM = 0.00030480000000000004
FACTOR_FT_TO_CM = 30.48
FACTOR_FT_TO_MM = 304.8
FACTOR_FT_TO_INCH = 12.000000000000002
FACTOR_FT_TO_YD = 0.33333333333333337
FACTOR_FT_TO_MI = 0.0001893939393939394
FACTOR_INCH_TO_M = 0.0254
FACTOR_INCH_TO_KM = 2.5399999999999997e-05
FACTOR_INCH_TO_CM = 2.54
FACTOR_INCH_TO_MM = 25.4
FACTOR_INCH_TO_FT = 0.08333333333333333
FACTOR_INCH_TO_YD = 0.027777777777777776
FACTOR_INCH_TO_MI = 1.5782828282828283e-05
FACTOR_YD_TO_M = 0.9144
FACTOR_YD_TO_KM = 0.0009144
FACTOR_YD_TO_CM = 91.44
FACTOR_YD_TO_MM = 914.4
FACTOR_YD_TO_FT = 3.0
FACTOR_YD_TO_INCH = 36.0
FACTOR_YD_TO_MI = 0.0005681818181818182
FACTOR_MI_TO_M = 1609.344
FACTOR_MI_TO_KM = 1.609344
FACTOR_MI_TO_CM = 160934.4
FACTOR_MI_TO_MM = 1609344.0
FACTOR_MI_TO_FT = 5280.0
FACTOR_MI_TO_INCH = 63360.00000000001
FACTOR_MI_TO_YD = 1760.0
FACTOR_KG_TO_G = 1000.0
FACTOR_KG_TO_LB = 2.2046226218487757
FACTOR_KG_TO_OZ = 35.27396194958041
FACTOR_KG_TO_T = 0.001
FACTOR_G_TO_KG = 0.001
FACTOR_G_TO_LB = 0.002204622621848776
FACTOR_G_TO_OZ = 0.035273961949580414
FACTOR_G_TO_T = 1e-06
FACTOR_LB_TO_KG = 0.45359237
FACTOR_LB_TO_G = 453.59237
FACTOR_LB_TO_OZ = 16.0
FACTOR_LB_TO_T = 0.00045359237000000004
FACTOR_OZ_TO_KG = 0.028349523125
FACTOR_OZ_TO_G = 28.349523125
FACTOR_OZ_TO_LB = 0.0625
FACTOR_OZ_TO_T = 2.8349523125000003e-05
FACTOR_T_TO_KG = 1000.0
FACTOR_T_TO_G = 1000000.0
FACTOR_T_TO_LB = 2204.622621848776
FACTOR_T_TO_OZ = 35273.961949580415
FACTOR_PA_TO_KPA = 0.001
FACTOR_PA_TO_BAR = 1e-05
FACTOR_PA_TO_PSI = 0.00014503773773021683
FACTOR_PA_TO_ATM = 9.869232667160129e-06
FACTOR_KPA_TO_PA = 1000.0
FACTOR_KPA_TO_BAR = 0.01
FACTOR_KPA_TO_PSI = 0.14503773773021683
FACTOR_KPA_TO_ATM = 0.009869232667160128
FACTOR_BAR_TO_PA = 100000.0
FACTOR_BAR_TO_KPA = 100.0
FACTOR_BAR_TO_PSI = 14.503773773021683
FACTOR_BAR_TO_ATM = 0.9869232667160128
FACTOR_PSI_TO_PA = 6894.757293168
FACTOR_PSI_TO_KPA = 6.8947572931679995
FACTOR_PSI_TO_BAR = 0.06894757293168
FACTOR_PSI_TO_ATM = 0.06804596390987416
FACTOR_ATM_TO_PA = 101325.0
FACTOR_ATM_TO_KPA = 101.325
FACTOR_ATM_TO_BAR = 1.01325
FACTOR_ATM_TO_PSI = 14.69594877551422
FACTOR_J_TO_KJ = 0.001
FACTOR_J_TO_CAL = 0.2390057361376673
FACTOR_J_TO_KCAL = 0.0002390057361376673
FACTOR_J_TO_KWH = 2.7777777777777776e-07
FACTOR_J_TO_BTU = 0.0009478171203133172
FACTOR_KJ_TO_J = 1000.0
FACTOR_KJ_TO_CAL = 239.0057361376673
FACTOR_KJ_TO_KCAL = 0.2390057361376673
FACTOR_KJ_TO_KWH = 0.0002777777777777778
FACTOR_KJ_TO_BTU = 0.9478171203133172
FACTOR_CAL_TO_J = 4.184
FACTOR_CAL_TO_KJ = 0.004184
FACTOR_CAL_TO_KCAL = 0.001
FACTOR_CAL_TO_KWH = 1.1622222222222223e-06
FACTOR_CAL_TO_BTU = 0.003965666831390919
FACTOR_KCAL_TO_J = 4184.0
FACTOR_KCAL_TO_KJ = 4.184
FACTOR_KCAL_TO_CAL = 1000.0
FACTOR_KCAL_TO_KWH = 0.0011622222222222223
FACTOR_KCAL_TO_BTU = 3.9656668313909194
FACTOR_KWH_TO_J = 3600000.0
FACTOR_KWH_TO_KJ = 3600.0
FACTOR_KWH_TO_CAL = 860420.6500956023
FACTOR_KWH_TO_KCAL = 860.4206500956022
FACTOR_KWH_TO_BTU = 3412.141633127942
FACTOR_BTU_TO_J = 1055.05585262
FACTOR_BTU_TO_KJ = 1.05505585262
FACTOR_BTU_TO_CAL = 252.1644007217973
FACTOR_BTU_TO_KCAL = 0.2521644007217973
FACTOR_BTU_TO_KWH = 0.0002930710701722222
FACTOR_L_TO_ML = 1000.0
FACTOR_L_TO_GAL = 0.26417205235814845
FACTOR_L_TO_QT = 1.0566882094325938
FACTOR_L_TO_CUP = 4.226752837730375
FACTOR_L_TO_M3 = 0.001
FACTOR_ML_TO_L = 0.001
FACTOR_ML_TO_GAL = 0.00026417205235814843
FACTOR_ML_TO_QT = 0.0010566882094325937
FACTOR_ML_TO_CUP = 0.004226752837730375
FACTOR_ML_TO_M3 = 1e-06
FACTOR_GAL_TO_L = 3.785411784
FACTOR_GAL_TO_ML = 3785.411784
FACTOR_GAL_TO_QT = 4.0
FACTOR_GAL_TO_CUP = 16.0
FACTOR_GAL_TO_M3 = 0.0037854117839999997
FACTOR_QT_TO_L = 0.946352946
FACTOR_QT_TO_ML = 946.352946
FACTOR_QT_TO_GAL = 0.25
FACTOR_QT_TO_CUP = 4.0
FACTOR_QT_TO_M3 = 0.0009463529459999999
FACTOR_CUP_TO_L = 0.2365882365
FACTOR_CUP_TO_ML = 236.5882365
FACTOR_CUP_TO_GAL = 0.0625
FACTOR_CUP_TO_QT = 0.25
FACTOR_CUP_TO_M3 = 0.00023658823649999998
FACTOR_M3_TO_L = 1000.0
FACTOR_M3_TO_ML = 1000000.0
FACTOR_M3_TO_GAL = 264.17205235814845
FACTOR_M3_TO_QT = 1056.6882094325938
FACTOR_M3_TO_CUP = 4226.752837730375
FACTOR_S_TO_MIN = 0.016666666666666666
FACTOR_S_TO_H = 0.0002777777777777778
FACTOR_S_TO_DAY = 1.1574074074074073e-05
FACTOR_S_TO_WEEK = 1.6534391534391535e-06
FACTOR_MIN_TO_S = 60.0
FACTOR_MIN_TO_H = 0.016666666666666666
FACTOR_MIN_TO_DAY = 0.0006944444444444445
FACTOR_MIN_TO_WEEK = 9.92063492063492e-05
FACTOR_H_TO_S = 3600.0
FACTOR_H_TO_MIN = 60.0
FACTOR_H_TO_DAY = 0.041666666666666664
FACTOR_H_TO_WEEK = 0.005952380952380952
FACTOR_DAY_TO_S = 86400.0
FACTOR_DAY_TO_MIN = 1440.0
FACTOR_DAY_TO_H = 24.0
FACTOR_DAY_TO_WEEK = 0.14285714285714285
FACTOR_WEEK_TO_S = 604800.0
FACTOR_WEEK_TO_MIN = 10080.0
FACTOR_WEEK_TO_H = 168.0
FACTOR_WEEK_TO_DAY = 7.0


def _check_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("value must be a number")
    if not math.isfinite(value):
        raise ValueError("value must be finite")


def _round(value):
    return round(value, PRECISION)


def m_to_km(value):
    _check_number(value)
    result = value * FACTOR_M_TO_KM
    return _round(result)


def m_to_cm(value):
    _check_number(value)
    result = value * FACTOR_M_TO_CM
    return _round(result)


def m_to_mm(value):
    _check_number(value)
    result = value * FACTOR_M_TO_MM
    return _round(result)


def m_to_ft(value):
    _check_number(value)
    result = value * FACTOR_M_TO_FT
    return _round(result)


def m_to_inch(value):
    _check_number(value)
    result = value * FACTOR_M_TO_INCH
    return _round(result)


def m_to_yd(value):
    _check_number(value)
    result = value * FACTOR_M_TO_YD
    return _round(result)


def m_to_mi(value):
    _check_number(value)
    result = value * FACTOR_M_TO_MI
    return _round(result)


def km_to_m(value):
    _check_number(value)
    result = value * FACTOR_KM_TO_M
    return _round(result)


def km_to_cm(value):
    _check_number(value)
    result = value * FACTOR_KM_TO_CM
    return _round(result)


def km_to_mm(value):
    _check_number(value)
    result = value * FACTOR_KM_TO_MM
    return _round(result)


def km_to_ft(value):
    _check_number(value)
    result = value * FACTOR_KM_TO_FT
    return _round(result)


def km_to_inch(value):
    _check_number(value)
    result = value * FACTOR_KM_TO_INCH
    return _round(result)


def km_to_yd(value):
    _check_number(value)
    result = value * FACTOR_KM_TO_YD
    return _round(result)


def km_to_mi(value):
    _check_number(value)
    result = value * FACTOR_KM_TO_MI
    return _round(result)


def cm_to_m(value):
    _check_number(value)
    result = value * FACTOR_CM_TO_M
    return _round(result)


def cm_to_km(value):
    _check_number(value)
    result = value * FACTOR_CM_TO_KM
    return _round(result)


def cm_to_mm(value):
    _check_number(value)
    result = value * FACTOR_CM_TO_MM
    return _round(result)


def cm_to_ft(value):
    _check_number(value)
    result = value * FACTOR_CM_TO_FT
    return _round(result)


def cm_to_inch(value):
    _check_number(value)
    result = value * FACTOR_CM_TO_INCH
    return _round(result)


def cm_to_yd(value):
    _check_number(value)
    result = value * FACTOR_CM_TO_YD
    return _round(result)


def cm_to_mi(value):
    _check_number(value)
    result = value * FACTOR_CM_TO_MI
    return _round(result)


def mm_to_m(value):
    _check_number(value)
    result = value * FACTOR_MM_TO_M
    return _round(result)


def mm_to_km(value):
    _check_number(value)
    result = value * FACTOR_MM_TO_KM
    return _round(result)


def mm_to_cm(value):
    _check_number(value)
    result = value * FACTOR_MM_TO_CM
    return _round(result)


def mm_to_ft(value):
    _check_number(value)
    result = value * FACTOR_MM_TO_FT
    return _round(result)


def mm_to_inch(value):
    _check_number(value)
    result = value * FACTOR_MM_TO_INCH
    return _round(result)


def mm_to_yd(value):
    _check_number(value)
    result = value * FACTOR_MM_TO_YD
    return _round(result)


def mm_to_mi(value):
    _check_number(value)
    result = value * FACTOR_MM_TO_MI
    return _round(result)


def ft_to_m(value):
    _check_number(value)
    result = value * FACTOR_FT_TO_M
    return _round(result)


def ft_to_km(value):
    _check_number(value)
    result = value * FACTOR_FT_TO_KM
    return _round(result)


def ft_to_cm(value):
    _check_number(value)
    result = value * FACTOR_FT_TO_CM
    return _round(result)


def ft_to_mm(value):
    _check_number(value)
    result = value * FACTOR_FT_TO_MM
    return _round(result)


def ft_to_inch(value):
    _check_number(value)
    result = value * FACTOR_FT_TO_INCH
    return _round(result)


def ft_to_yd(value):
    _check_number(value)
    result = value * FACTOR_FT_TO_YD
    return _round(result)


def ft_to_mi(value):
    _check_number(value)
    result = value * FACTOR_FT_TO_MI
    return _round(result)


def inch_to_m(value):
    _check_number(value)
    result = value * FACTOR_INCH_TO_M
    return _round(result)


def inch_to_km(value):
    _check_number(value)
    result = value * FACTOR_INCH_TO_KM
    return _round(result)


def inch_to_cm(value):
    _check_number(value)
    result = value * FACTOR_INCH_TO_CM
    return _round(result)


def inch_to_mm(value):
    _check_number(value)
    result = value * FACTOR_INCH_TO_MM
    return _round(result)


def inch_to_ft(value):
    _check_number(value)
    result = value * FACTOR_INCH_TO_FT
    return _round(result)


def inch_to_yd(value):
    _check_number(value)
    result = value * FACTOR_INCH_TO_YD
    return _round(result)


def inch_to_mi(value):
    _check_number(value)
    result = value * FACTOR_INCH_TO_MI
    return _round(result)


def yd_to_m(value):
    _check_number(value)
    result = value * FACTOR_YD_TO_M
    return _round(result)


def yd_to_km(value):
    _check_number(value)
    result = value * FACTOR_YD_TO_KM
    return _round(result)


def yd_to_cm(value):
    _check_number(value)
    result = value * FACTOR_YD_TO_CM
    return _round(result)


def yd_to_mm(value):
    _check_number(value)
    result = value * FACTOR_YD_TO_MM
    return _round(result)


def yd_to_ft(value):
    _check_number(value)
    result = value * FACTOR_YD_TO_FT
    return _round(result)


def yd_to_inch(value):
    _check_number(value)
    result = value * FACTOR_YD_TO_INCH
    return _round(result)


def yd_to_mi(value):
    _check_number(value)
    result = value * FACTOR_YD_TO_MI
    return _round(result)


def mi_to_m(value):
    _check_number(value)
    result = value * FACTOR_MI_TO_M
    return _round(result)


def mi_to_km(value):
    _check_number(value)
    result = value * FACTOR_MI_TO_KM
    return _round(result)


def mi_to_cm(value):
    _check_number(value)
    result = value * FACTOR_MI_TO_CM
    return _round(result)


def mi_to_mm(value):
    _check_number(value)
    result = value * FACTOR_MI_TO_MM
    return _round(result)


def mi_to_ft(value):
    _check_number(value)
    result = value * FACTOR_MI_TO_FT
    return _round(result)


def mi_to_inch(value):
    _check_number(value)
    result = value * FACTOR_MI_TO_INCH
    return _round(result)


def mi_to_yd(value):
    _check_number(value)
    result = value * FACTOR_MI_TO_YD
    return _round(result)


def kg_to_g(value):
    _check_number(value)
    result = value * FACTOR_KG_TO_G
    return _round(result)


def kg_to_lb(value):
    _check_number(value)
    result = value * FACTOR_KG_TO_LB
    return _round(result)


def kg_to_oz(value):
    _check_number(value)
    result = value * FACTOR_KG_TO_OZ
    return _round(result)


def kg_to_t(value):
    _check_number(value)
    result = value * FACTOR_KG_TO_T
    return _round(result)


def g_to_kg(value):
    _check_number(value)
    result = value * FACTOR_G_TO_KG
    return _round(result)


def g_to_lb(value):
    _check_number(value)
    result = value * FACTOR_G_TO_LB
    return _round(result)


def g_to_oz(value):
    _check_number(value)
    result = value * FACTOR_G_TO_OZ
    return _round(result)


def g_to_t(value):
    _check_number(value)
    result = value * FACTOR_G_TO_T
    return _round(result)


def lb_to_kg(value):
    _check_number(value)
    result = value * FACTOR_LB_TO_KG
    return _round(result)


def lb_to_g(value):
    _check_number(value)
    result = value * FACTOR_LB_TO_G
    return _round(result)


def lb_to_oz(value):
    _check_number(value)
    result = value * FACTOR_LB_TO_OZ
    return _round(result)


def lb_to_t(value):
    _check_number(value)
    result = value * FACTOR_LB_TO_T
    return _round(result)


def oz_to_kg(value):
    _check_number(value)
    result = value * FACTOR_OZ_TO_KG
    return _round(result)


def oz_to_g(value):
    _check_number(value)
    result = value * FACTOR_OZ_TO_G
    return _round(result)


def oz_to_lb(value):
    _check_number(value)
    result = value * FACTOR_OZ_TO_LB
    return _round(result)


def oz_to_t(value):
    _check_number(value)
    result = value * FACTOR_OZ_TO_T
    return _round(result)


def t_to_kg(value):
    _check_number(value)
    result = value * FACTOR_T_TO_KG
    return _round(result)


def t_to_g(value):
    _check_number(value)
    result = value * FACTOR_T_TO_G
    return _round(result)


def t_to_lb(value):
    _check_number(value)
    result = value * FACTOR_T_TO_LB
    return _round(result)


def t_to_oz(value):
    _check_number(value)
    result = value * FACTOR_T_TO_OZ
    return _round(result)


def pa_to_kpa(value):
    _check_number(value)
    result = value * FACTOR_PA_TO_KPA
    return _round(result)


def pa_to_bar(value):
    _check_number(value)
    result = value * FACTOR_PA_TO_BAR
    return _round(result)


def pa_to_psi(value):
    _check_number(value)
    result = value * FACTOR_PA_TO_PSI
    return _round(result)


def pa_to_atm(value):
    _check_number(value)
    result = value * FACTOR_PA_TO_ATM
    return _round(result)


def kpa_to_pa(value):
    _check_number(value)
    result = value * FACTOR_KPA_TO_PA
    return _round(result)


def kpa_to_bar(value):
    _check_number(value)
    result = value * FACTOR_KPA_TO_BAR
    return _round(result)


def kpa_to_psi(value):
    _check_number(value)
    result = value * FACTOR_KPA_TO_PSI
    return _round(result)


def kpa_to_atm(value):
    _check_number(value)
    result = value * FACTOR_KPA_TO_ATM
    return _round(result)


def bar_to_pa(value):
    _check_number(value)
    result = value * FACTOR_BAR_TO_PA
    return _round(result)


def bar_to_kpa(value):
    _check_number(value)
    result = value * FACTOR_BAR_TO_KPA
    return _round(result)


def bar_to_psi(value):
    _check_number(value)
    result = value * FACTOR_BAR_TO_PSI
    return _round(result)


def bar_to_atm(value):
    _check_number(value)
    result = value * FACTOR_BAR_TO_ATM
    return _round(result)


def psi_to_pa(value):
    _check_number(value)
    result = value * FACTOR_PSI_TO_PA
    return _round(result)


def psi_to_kpa(value):
    _check_number(value)
    result = value * FACTOR_PSI_TO_KPA
    return _round(result)


def psi_to_bar(value):
    _check_number(value)
    result = value * FACTOR_PSI_TO_BAR
    return _round(result)


def psi_to_atm(value):
    _check_number(value)
    result = value * FACTOR_PSI_TO_ATM
    return _round(result)


def atm_to_pa(value):
    _check_number(value)
    result = value * FACTOR_ATM_TO_PA
    return _round(result)


def atm_to_kpa(value):
    _check_number(value)
    result = value * FACTOR_ATM_TO_KPA
    return _round(result)


def atm_to_bar(value):
    _check_number(value)
    result = value * FACTOR_ATM_TO_BAR
    return _round(result)


def atm_to_psi(value):
    _check_number(value)
    result = value * FACTOR_ATM_TO_PSI
    return _round(result)


def j_to_kj(value):
    _check_number(value)
    result = value * FACTOR_J_TO_KJ
    return _round(result)


def j_to_cal(value):
    _check_number(value)
    result = value * FACTOR_J_TO_CAL
    return _round(result)


def j_to_kcal(value):
    _check_number(value)
    result = value * FACTOR_J_TO_KCAL
    return _round(result)


def j_to_kwh(value):
    _check_number(value)
    result = value * FACTOR_J_TO_KWH
    return _round(result)


def j_to_btu(value):
    _check_number(value)
    result = value * FACTOR_J_TO_BTU
    return _round(result)


def kj_to_j(value):
    _check_number(value)
    result = value * FACTOR_KJ_TO_J
    return _round(result)


def kj_to_cal(value):
    _check_number(value)
    result = value * FACTOR_KJ_TO_CAL
    return _round(result)


def kj_to_kcal(value):
    _check_number(value)
    result = value * FACTOR_KJ_TO_KCAL
    return _round(result)


def kj_to_kwh(value):
    _check_number(value)
    result = value * FACTOR_KJ_TO_KWH
    return _round(result)


def kj_to_btu(value):
    _check_number(value)
    result = value * FACTOR_KJ_TO_BTU
    return _round(result)


def cal_to_j(value):
    _check_number(value)
    result = value * FACTOR_CAL_TO_J
    return _round(result)


def cal_to_kj(value):
    _check_number(value)
    result = value * FACTOR_CAL_TO_KJ
    return _round(result)


def cal_to_kcal(value):
    _check_number(value)
    result = value * FACTOR_CAL_TO_KCAL
    return _round(result)


def cal_to_kwh(value):
    _check_number(value)
    result = value * FACTOR_CAL_TO_KWH
    return _round(result)


def cal_to_btu(value):
    _check_number(value)
    result = value * FACTOR_CAL_TO_BTU
    return _round(result)


def kcal_to_j(value):
    _check_number(value)
    result = value * FACTOR_KCAL_TO_J
    return _round(result)


def kcal_to_kj(value):
    _check_number(value)
    result = value * FACTOR_KCAL_TO_KJ
    return _round(result)


def kcal_to_cal(value):
    _check_number(value)
    result = value * FACTOR_KCAL_TO_CAL
    return _round(result)


def kcal_to_kwh(value):
    _check_number(value)
    result = value * FACTOR_KCAL_TO_KWH
    return _round(result)


def kcal_to_btu(value):
    _check_number(value)
    result = value * FACTOR_KCAL_TO_BTU
    return _round(result)


def kwh_to_j(value):
    _check_number(value)
    result = value * FACTOR_KWH_TO_J
    return _round(result)


def kwh_to_kj(value):
    _check_number(value)
    result = value * FACTOR_KWH_TO_KJ
    return _round(result)


def kwh_to_cal(value):
    _check_number(value)
    result = value * FACTOR_KWH_TO_CAL
    return _round(result)


def kwh_to_kcal(value):
    _check_number(value)
    result = value * FACTOR_KWH_TO_KCAL
    return _round(result)


def kwh_to_btu(value):
    _check_number(value)
    result = value * FACTOR_KWH_TO_BTU
    return _round(result)


def btu_to_j(value):
    _check_number(value)
    result = value * FACTOR_BTU_TO_J
    return _round(result)


def btu_to_kj(value):
    _check_number(value)
    result = value * FACTOR_BTU_TO_KJ
    return _round(result)


def btu_to_cal(value):
    _check_number(value)
    result = value * FACTOR_BTU_TO_CAL
    return _round(result)


def btu_to_kcal(value):
    _check_number(value)
    result = value * FACTOR_BTU_TO_KCAL
    return _round(result)


def btu_to_kwh(value):
    _check_number(value)
    result = value * FACTOR_BTU_TO_KWH
    return _round(result)


def l_to_ml(value):
    _check_number(value)
    result = value * FACTOR_L_TO_ML
    return _round(result)


def l_to_gal(value):
    _check_number(value)
    result = value * FACTOR_L_TO_GAL
    return _round(result)


def l_to_qt(value):
    _check_number(value)
    result = value * FACTOR_L_TO_QT
    return _round(result)


def l_to_cup(value):
    _check_number(value)
    result = value * FACTOR_L_TO_CUP
    return _round(result)


def l_to_m3(value):
    _check_number(value)
    result = value * FACTOR_L_TO_M3
    return _round(result)


def ml_to_l(value):
    _check_number(value)
    result = value * FACTOR_ML_TO_L
    return _round(result)


def ml_to_gal(value):
    _check_number(value)
    result = value * FACTOR_ML_TO_GAL
    return _round(result)


def ml_to_qt(value):
    _check_number(value)
    result = value * FACTOR_ML_TO_QT
    return _round(result)


def ml_to_cup(value):
    _check_number(value)
    result = value * FACTOR_ML_TO_CUP
    return _round(result)


def ml_to_m3(value):
    _check_number(value)
    result = value * FACTOR_ML_TO_M3
    return _round(result)


def gal_to_l(value):
    _check_number(value)
    result = value * FACTOR_GAL_TO_L
    return _round(result)


def gal_to_ml(value):
    _check_number(value)
    result = value * FACTOR_GAL_TO_ML
    return _round(result)


def gal_to_qt(value):
    _check_number(value)
    result = value * FACTOR_GAL_TO_QT
    return _round(result)


def gal_to_cup(value):
    _check_number(value)
    result = value * FACTOR_GAL_TO_CUP
    return _round(result)


def gal_to_m3(value):
    _check_number(value)
    result = value * FACTOR_GAL_TO_M3
    return _round(result)


def qt_to_l(value):
    _check_number(value)
    result = value * FACTOR_QT_TO_L
    return _round(result)


def qt_to_ml(value):
    _check_number(value)
    result = value * FACTOR_QT_TO_ML
    return _round(result)


def qt_to_gal(value):
    _check_number(value)
    result = value * FACTOR_QT_TO_GAL
    return _round(result)


def qt_to_cup(value):
    _check_number(value)
    result = value * FACTOR_QT_TO_CUP
    return _round(result)


def qt_to_m3(value):
    _check_number(value)
    result = value * FACTOR_QT_TO_M3
    return _round(result)


def cup_to_l(value):
    _check_number(value)
    result = value * FACTOR_CUP_TO_L
    return _round(result)


def cup_to_ml(value):
    _check_number(value)
    result = value * FACTOR_CUP_TO_ML
    return _round(result)


def cup_to_gal(value):
    _check_number(value)
    result = value * FACTOR_CUP_TO_GAL
    return _round(result)


def cup_to_qt(value):
    _check_number(value)
    result = value * FACTOR_CUP_TO_QT
    return _round(result)


def cup_to_m3(value):
    _check_number(value)
    result = value * FACTOR_CUP_TO_M3
    return _round(result)


def m3_to_l(value):
    _check_number(value)
    result = value * FACTOR_M3_TO_L
    return _round(result)


def m3_to_ml(value):
    _check_number(value)
    result = value * FACTOR_M3_TO_ML
    return _round(result)


def m3_to_gal(value):
    _check_number(value)
    result = value * FACTOR_M3_TO_GAL
    return _round(result)


def m3_to_qt(value):
    _check_number(value)
    result = value * FACTOR_M3_TO_QT
    return _round(result)


def m3_to_cup(value):
    _check_number(value)
    result = value * FACTOR_M3_TO_CUP
    return _round(result)


def s_to_min(value):
    _check_number(value)
    result = value * FACTOR_S_TO_MIN
    return _round(result)


def s_to_h(value):
    _check_number(value)
    result = value * FACTOR_S_TO_H
    return _round(result)


def s_to_day(value):
    _check_number(value)
    result = value * FACTOR_S_TO_DAY
    return _round(result)


def s_to_week(value):
    _check_number(value)
    result = value * FACTOR_S_TO_WEEK
    return _round(result)


def min_to_s(value):
    _check_number(value)
    result = value * FACTOR_MIN_TO_S
    return _round(result)


def min_to_h(value):
    _check_number(value)
    result = value * FACTOR_MIN_TO_H
    return _round(result)


def min_to_day(value):
    _check_number(value)
    result = value * FACTOR_MIN_TO_DAY
    return _round(result)


def min_to_week(value):
    _check_number(value)
    result = value * FACTOR_MIN_TO_WEEK
    return _round(result)


def h_to_s(value):
    _check_number(value)
    result = value * FACTOR_H_TO_S
    return _round(result)


def h_to_min(value):
    _check_number(value)
    result = value * FACTOR_H_TO_MIN
    return _round(result)


def h_to_day(value):
    _check_number(value)
    result = value * FACTOR_H_TO_DAY
    return _round(result)


def h_to_week(value):
    _check_number(value)
    result = value * FACTOR_H_TO_WEEK
    return _round(result)


def day_to_s(value):
    _check_number(value)
    result = value * FACTOR_DAY_TO_S
    return _round(result)


def day_to_min(value):
    _check_number(value)
    result = value * FACTOR_DAY_TO_MIN
    return _round(result)


def day_to_h(value):
    _check_number(value)
    result = value * FACTOR_DAY_TO_H
    return _round(result)


def day_to_week(value):
    _check_number(value)
    result = value * FACTOR_DAY_TO_WEEK
    return _round(result)


def week_to_s(value):
    _check_number(value)
    result = value * FACTOR_WEEK_TO_S
    return _round(result)


def week_to_min(value):
    _check_number(value)
    result = value * FACTOR_WEEK_TO_MIN
    return _round(result)


def week_to_h(value):
    _check_number(value)
    result = value * FACTOR_WEEK_TO_H
    return _round(result)


def week_to_day(value):
    _check_number(value)
    result = value * FACTOR_WEEK_TO_DAY
    return _round(result)


REGISTRY = {
    ("m", "km"): FACTOR_M_TO_KM,
    ("m", "cm"): FACTOR_M_TO_CM,
    ("m", "mm"): FACTOR_M_TO_MM,
    ("m", "ft"): FACTOR_M_TO_FT,
    ("m", "inch"): FACTOR_M_TO_INCH,
    ("m", "yd"): FACTOR_M_TO_YD,
    ("m", "mi"): FACTOR_M_TO_MI,
    ("km", "m"): FACTOR_KM_TO_M,
    ("km", "cm"): FACTOR_KM_TO_CM,
    ("km", "mm"): FACTOR_KM_TO_MM,
    ("km", "ft"): FACTOR_KM_TO_FT,
    ("km", "inch"): FACTOR_KM_TO_INCH,
    ("km", "yd"): FACTOR_KM_TO_YD,
    ("km", "mi"): FACTOR_KM_TO_MI,
    ("cm", "m"): FACTOR_CM_TO_M,
    ("cm", "km"): FACTOR_CM_TO_KM,
    ("cm", "mm"): FACTOR_CM_TO_MM,
    ("cm", "ft"): FACTOR_CM_TO_FT,
    ("cm", "inch"): FACTOR_CM_TO_INCH,
    ("cm", "yd"): FACTOR_CM_TO_YD,
    ("cm", "mi"): FACTOR_CM_TO_MI,
    ("mm", "m"): FACTOR_MM_TO_M,
    ("mm", "km"): FACTOR_MM_TO_KM,
    ("mm", "cm"): FACTOR_MM_TO_CM,
    ("mm", "ft"): FACTOR_MM_TO_FT,
    ("mm", "inch"): FACTOR_MM_TO_INCH,
    ("mm", "yd"): FACTOR_MM_TO_YD,
    ("mm", "mi"): FACTOR_MM_TO_MI,
    ("ft", "m"): FACTOR_FT_TO_M,
    ("ft", "km"): FACTOR_FT_TO_KM,
    ("ft", "cm"): FACTOR_FT_TO_CM,
    ("ft", "mm"): FACTOR_FT_TO_MM,
    ("ft", "inch"): FACTOR_FT_TO_INCH,
    ("ft", "yd"): FACTOR_FT_TO_YD,
    ("ft", "mi"): FACTOR_FT_TO_MI,
    ("inch", "m"): FACTOR_INCH_TO_M,
    ("inch", "km"): FACTOR_INCH_TO_KM,
    ("inch", "cm"): FACTOR_INCH_TO_CM,
    ("inch", "mm"): FACTOR_INCH_TO_MM,
    ("inch", "ft"): FACTOR_INCH_TO_FT,
    ("inch", "yd"): FACTOR_INCH_TO_YD,
    ("inch", "mi"): FACTOR_INCH_TO_MI,
    ("yd", "m"): FACTOR_YD_TO_M,
    ("yd", "km"): FACTOR_YD_TO_KM,
    ("yd", "cm"): FACTOR_YD_TO_CM,
    ("yd", "mm"): FACTOR_YD_TO_MM,
    ("yd", "ft"): FACTOR_YD_TO_FT,
    ("yd", "inch"): FACTOR_YD_TO_INCH,
    ("yd", "mi"): FACTOR_YD_TO_MI,
    ("mi", "m"): FACTOR_MI_TO_M,
    ("mi", "km"): FACTOR_MI_TO_KM,
    ("mi", "cm"): FACTOR_MI_TO_CM,
    ("mi", "mm"): FACTOR_MI_TO_MM,
    ("mi", "ft"): FACTOR_MI_TO_FT,
    ("mi", "inch"): FACTOR_MI_TO_INCH,
    ("mi", "yd"): FACTOR_MI_TO_YD,
    ("kg", "g"): FACTOR_KG_TO_G,
    ("kg", "lb"): FACTOR_KG_TO_LB,
    ("kg", "oz"): FACTOR_KG_TO_OZ,
    ("kg", "t"): FACTOR_KG_TO_T,
    ("g", "kg"): FACTOR_G_TO_KG,
    ("g", "lb"): FACTOR_G_TO_LB,
    ("g", "oz"): FACTOR_G_TO_OZ,
    ("g", "t"): FACTOR_G_TO_T,
    ("lb", "kg"): FACTOR_LB_TO_KG,
    ("lb", "g"): FACTOR_LB_TO_G,
    ("lb", "oz"): FACTOR_LB_TO_OZ,
    ("lb", "t"): FACTOR_LB_TO_T,
    ("oz", "kg"): FACTOR_OZ_TO_KG,
    ("oz", "g"): FACTOR_OZ_TO_G,
    ("oz", "lb"): FACTOR_OZ_TO_LB,
    ("oz", "t"): FACTOR_OZ_TO_T,
    ("t", "kg"): FACTOR_T_TO_KG,
    ("t", "g"): FACTOR_T_TO_G,
    ("t", "lb"): FACTOR_T_TO_LB,
    ("t", "oz"): FACTOR_T_TO_OZ,
    ("pa", "kpa"): FACTOR_PA_TO_KPA,
    ("pa", "bar"): FACTOR_PA_TO_BAR,
    ("pa", "psi"): FACTOR_PA_TO_PSI,
    ("pa", "atm"): FACTOR_PA_TO_ATM,
    ("kpa", "pa"): FACTOR_KPA_TO_PA,
    ("kpa", "bar"): FACTOR_KPA_TO_BAR,
    ("kpa", "psi"): FACTOR_KPA_TO_PSI,
    ("kpa", "atm"): FACTOR_KPA_TO_ATM,
    ("bar", "pa"): FACTOR_BAR_TO_PA,
    ("bar", "kpa"): FACTOR_BAR_TO_KPA,
    ("bar", "psi"): FACTOR_BAR_TO_PSI,
    ("bar", "atm"): FACTOR_BAR_TO_ATM,
    ("psi", "pa"): FACTOR_PSI_TO_PA,
    ("psi", "kpa"): FACTOR_KPA_TO_PSI,
    ("psi", "bar"): FACTOR_PSI_TO_BAR,
    ("psi", "atm"): FACTOR_PSI_TO_ATM,
    ("atm", "pa"): FACTOR_ATM_TO_PA,
    ("atm", "kpa"): FACTOR_ATM_TO_KPA,
    ("atm", "bar"): FACTOR_ATM_TO_BAR,
    ("atm", "psi"): FACTOR_ATM_TO_PSI,
    ("j", "kj"): FACTOR_J_TO_KJ,
    ("j", "cal"): FACTOR_J_TO_CAL,
    ("j", "kcal"): FACTOR_J_TO_KCAL,
    ("j", "kwh"): FACTOR_J_TO_KWH,
    ("j", "btu"): FACTOR_J_TO_BTU,
    ("kj", "j"): FACTOR_KJ_TO_J,
    ("kj", "cal"): FACTOR_KJ_TO_CAL,
    ("kj", "kcal"): FACTOR_KJ_TO_KCAL,
    ("kj", "kwh"): FACTOR_KJ_TO_KWH,
    ("kj", "btu"): FACTOR_KJ_TO_BTU,
    ("cal", "j"): FACTOR_CAL_TO_J,
    ("cal", "kj"): FACTOR_CAL_TO_KJ,
    ("cal", "kcal"): FACTOR_CAL_TO_KCAL,
    ("cal", "kwh"): FACTOR_CAL_TO_KWH,
    ("cal", "btu"): FACTOR_CAL_TO_BTU,
    ("kcal", "j"): FACTOR_KCAL_TO_J,
    ("kcal", "kj"): FACTOR_KCAL_TO_KJ,
    ("kcal", "cal"): FACTOR_KCAL_TO_CAL,
    ("kcal", "kwh"): FACTOR_KCAL_TO_KWH,
    ("kcal", "btu"): FACTOR_KCAL_TO_BTU,
    ("kwh", "j"): FACTOR_KWH_TO_J,
    ("kwh", "kj"): FACTOR_KWH_TO_KJ,
    ("kwh", "cal"): FACTOR_KWH_TO_CAL,
    ("kwh", "kcal"): FACTOR_KWH_TO_KCAL,
    ("kwh", "btu"): FACTOR_KWH_TO_BTU,
    ("btu", "j"): FACTOR_BTU_TO_J,
    ("btu", "kj"): FACTOR_BTU_TO_KJ,
    ("btu", "cal"): FACTOR_BTU_TO_CAL,
    ("btu", "kcal"): FACTOR_BTU_TO_KCAL,
    ("btu", "kwh"): FACTOR_BTU_TO_KWH,
    ("l", "ml"): FACTOR_L_TO_ML,
    ("l", "gal"): FACTOR_L_TO_GAL,
    ("l", "qt"): FACTOR_L_TO_QT,
    ("l", "cup"): FACTOR_L_TO_CUP,
    ("l", "m3"): FACTOR_L_TO_M3,
    ("ml", "l"): FACTOR_ML_TO_L,
    ("ml", "gal"): FACTOR_ML_TO_GAL,
    ("ml", "qt"): FACTOR_ML_TO_QT,
    ("ml", "cup"): FACTOR_ML_TO_CUP,
    ("ml", "m3"): FACTOR_ML_TO_M3,
    ("gal", "l"): FACTOR_GAL_TO_L,
    ("gal", "ml"): FACTOR_GAL_TO_ML,
    ("gal", "qt"): FACTOR_GAL_TO_QT,
    ("gal", "cup"): FACTOR_GAL_TO_CUP,
    ("gal", "m3"): FACTOR_GAL_TO_M3,
    ("qt", "l"): FACTOR_QT_TO_L,
    ("qt", "ml"): FACTOR_QT_TO_ML,
    ("qt", "gal"): FACTOR_QT_TO_GAL,
    ("qt", "cup"): FACTOR_QT_TO_CUP,
    ("qt", "m3"): FACTOR_QT_TO_M3,
    ("cup", "l"): FACTOR_CUP_TO_L,
    ("cup", "ml"): FACTOR_CUP_TO_ML,
    ("cup", "gal"): FACTOR_CUP_TO_GAL,
    ("cup", "qt"): FACTOR_CUP_TO_QT,
    ("cup", "m3"): FACTOR_CUP_TO_M3,
    ("m3", "l"): FACTOR_M3_TO_L,
    ("m3", "ml"): FACTOR_M3_TO_ML,
    ("m3", "gal"): FACTOR_M3_TO_GAL,
    ("m3", "qt"): FACTOR_M3_TO_QT,
    ("m3", "cup"): FACTOR_M3_TO_CUP,
    ("s", "min"): FACTOR_S_TO_MIN,
    ("s", "h"): FACTOR_S_TO_H,
    ("s", "day"): FACTOR_S_TO_DAY,
    ("s", "week"): FACTOR_S_TO_WEEK,
    ("min", "s"): FACTOR_MIN_TO_S,
    ("min", "h"): FACTOR_MIN_TO_H,
    ("min", "day"): FACTOR_MIN_TO_DAY,
    ("min", "week"): FACTOR_MIN_TO_WEEK,
    ("h", "s"): FACTOR_H_TO_S,
    ("h", "min"): FACTOR_H_TO_MIN,
    ("h", "day"): FACTOR_H_TO_DAY,
    ("h", "week"): FACTOR_H_TO_WEEK,
    ("day", "s"): FACTOR_DAY_TO_S,
    ("day", "min"): FACTOR_DAY_TO_MIN,
    ("day", "h"): FACTOR_DAY_TO_H,
    ("day", "week"): FACTOR_DAY_TO_WEEK,
    ("week", "s"): FACTOR_WEEK_TO_S,
    ("week", "min"): FACTOR_WEEK_TO_MIN,
    ("week", "h"): FACTOR_WEEK_TO_H,
    ("week", "day"): FACTOR_WEEK_TO_DAY,
}


def convert(src, dst, value):
    _check_number(value)
    src, dst = src.strip().lower(), dst.strip().lower()
    if src == dst:
        return float(value)
    try:
        factor = REGISTRY[(src, dst)]
    except KeyError:
        raise ValueError(f"cannot convert {src} to {dst}") from None
    return _round(value * factor)
