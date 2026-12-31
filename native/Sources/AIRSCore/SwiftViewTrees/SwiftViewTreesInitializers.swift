/// §8.2: `docs/swift/swift_view_trees_initializers.json`, from the SDK it names: symbol, row kind, register of
/// the function, register of its context, 1 for a title key, register of the id or -1.
enum SwiftViewTreeInitializers {
    static let sdk = "27.3"

    static let table = #"""
        $s7SwiftUI11WindowGroupV2id3for7content12defaultValueACyAA09PresentedC7ContentVyqd__qd_0_GGSS_qd__mqd_0_AA7BindingVyqd__Gcqd__yctcAJRszSeRd__SERd__SHRd__AA4ViewRd_0_r0_lufC closure 3 4 0 0
        $s7SwiftUI11WindowGroupV2id3for7contentACyAA09PresentedC7ContentVyqd__qd_0_GGSS_qd__mqd_0_AA7BindingVyqd__SgGctcAIRszSeRd__SERd__SHRd__AA4ViewRd_0_r0_lufC closure 3 4 0 0
        $s7SwiftUI11WindowGroupV2id5title11lazyContentACyxGSSSg_AA4TextVSgxyctcfC closure 6 7 0 0
        $s7SwiftUI11WindowGroupV2id7contentACyxGSS_xyXEtcfC closure 2 3 0 0
        $s7SwiftUI11WindowGroupV3for7content12defaultValueACyAA09PresentedC7ContentVyqd__qd_0_GGqd__m_qd_0_AA7BindingVyqd__Gcqd__yctcAIRszSeRd__SERd__SHRd__AA4ViewRd_0_r0_lufC closure 1 2 0 -1
        $s7SwiftUI11WindowGroupV3for7contentACyAA09PresentedC7ContentVyqd__qd_0_GGqd__m_qd_0_AA7BindingVyqd__SgGctcAHRszSeRd__SERd__SHRd__AA4ViewRd_0_r0_lufC closure 1 2 0 -1
        $s7SwiftUI11WindowGroupV7contentACyxGxyXE_tcfC closure 0 1 0 -1
        $s7SwiftUI11WindowGroupV_2id3for7content12defaultValueACyAA09PresentedC7ContentVyqd_0_qd_1_GGqd___SSqd_0_mqd_1_AA7BindingVyqd_0_Gcqd_0_yctcAJRszSyRd__SeRd_0_SERd_0_SHRd_0_AA4ViewRd_1_r1_lufC closure 4 5 0 1
        $s7SwiftUI11WindowGroupV_2id3for7contentACyAA09PresentedC7ContentVyqd_0_qd_1_GGqd___SSqd_0_mqd_1_AA7BindingVyqd_0_SgGctcAIRszSyRd__SeRd_0_SERd_0_SHRd_0_AA4ViewRd_1_r1_lufC closure 4 5 0 1
        $s7SwiftUI11WindowGroupV_2id7contentACyxGAA18LocalizedStringKeyV_SSxyXEtcfC closure 6 7 1 4
        $s7SwiftUI11WindowGroupV_2id7contentACyxGAA4TextV_SSxyXEtcfC closure 6 7 0 4
        $s7SwiftUI11WindowGroupV_2id7contentACyxGqd___SSxyXEtcSyRd__lufC closure 3 4 0 1
        $s7SwiftUI11WindowGroupV_3for7content12defaultValueACyAA09PresentedC7ContentVyqd_0_qd_1_GGqd___qd_0_mqd_1_AA7BindingVyqd_0_Gcqd_0_yctcAIRszSyRd__SeRd_0_SERd_0_SHRd_0_AA4ViewRd_1_r1_lufC closure 2 3 0 -1
        $s7SwiftUI11WindowGroupV_3for7content12defaultValueACyAA09PresentedC7ContentVyqd__qd_0_GGAA18LocalizedStringKeyV_qd__mqd_0_AA7BindingVyqd__Gcqd__yctcAIRszSeRd__SERd__SHRd__AA4ViewRd_0_r0_lufC closure 5 6 1 -1
        $s7SwiftUI11WindowGroupV_3for7content12defaultValueACyAA09PresentedC7ContentVyqd__qd_0_GGAA4TextV_qd__mqd_0_AA7BindingVyqd__Gcqd__yctcAIRszSeRd__SERd__SHRd__AA4ViewRd_0_r0_lufC closure 5 6 0 -1
        $s7SwiftUI11WindowGroupV_3for7contentACyAA09PresentedC7ContentVyqd_0_qd_1_GGqd___qd_0_mqd_1_AA7BindingVyqd_0_SgGctcAHRszSyRd__SeRd_0_SERd_0_SHRd_0_AA4ViewRd_1_r1_lufC closure 2 3 0 -1
        $s7SwiftUI11WindowGroupV_3for7contentACyAA09PresentedC7ContentVyqd__qd_0_GGAA18LocalizedStringKeyV_qd__mqd_0_AA7BindingVyqd__SgGctcAHRszSeRd__SERd__SHRd__AA4ViewRd_0_r0_lufC closure 5 6 1 -1
        $s7SwiftUI11WindowGroupV_3for7contentACyAA09PresentedC7ContentVyqd__qd_0_GGAA4TextV_qd__mqd_0_AA7BindingVyqd__SgGctcAHRszSeRd__SERd__SHRd__AA4ViewRd_0_r0_lufC closure 5 6 0 -1
        $s7SwiftUI11WindowGroupV_7contentACyxGAA18LocalizedStringKeyV_xyXEtcfC closure 4 5 1 -1
        $s7SwiftUI11WindowGroupV_7contentACyxGAA4TextV_xyXEtcfC closure 4 5 0 -1
        $s7SwiftUI11WindowGroupV_7contentACyxGqd___xyXEtcSyRd__lufC closure 1 2 0 -1
        $s7SwiftUI12MenuBarExtraV10isInserted7content5labelACyxq_GAA7BindingVySbG_q_yXExyXEtcfC closure 3 4 0 -1
        $s7SwiftUI12MenuBarExtraV7content5labelACyxq_Gq_yXE_xyXEtcfC closure 0 1 0 -1
        $s7SwiftUI12MenuBarExtraVA2A4TextVRszrlE_10isInserted7contentACyAEq_Gqd___AA7BindingVySbGq_yXEtcSyRd__lufC closure 4 5 0 -1
        $s7SwiftUI12MenuBarExtraVA2A4TextVRszrlE_7contentACyAEq_GAA18LocalizedStringKeyV_q_yXEtcfC closure 4 5 1 -1
        $s7SwiftUI12MenuBarExtraVA2A4TextVRszrlE_7contentACyAEq_Gqd___q_yXEtcSyRd__lufC closure 1 2 0 -1
        $s7SwiftUI12MenuBarExtraVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_06systemH010isInserted7contentACyAJq_Gqd___SSAA7BindingVySbGq_yXEtcSyRd__lufC closure 6 7 0 -1
        $s7SwiftUI12MenuBarExtraVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_06systemH07contentACyAJq_GAA18LocalizedStringKeyV_SSq_yXEtcfC closure 6 7 1 -1
        $s7SwiftUI12MenuBarExtraVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_06systemH07contentACyAJq_Gqd___SSq_yXEtcSyRd__lufC closure 3 4 0 -1
        $s7SwiftUI12MenuBarExtraVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_5image10isInserted7contentACyAJq_Gqd___21DeveloperToolsSupport0H8ResourceVAA7BindingVySbGq_yXEtcSyRd__lufC closure 5 6 0 -1
        $s7SwiftUI12MenuBarExtraVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_5image10isInserted7contentACyAJq_Gqd___SSAA7BindingVySbGq_yXEtcSyRd__lufC closure 6 7 0 -1
        $s7SwiftUI12MenuBarExtraVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_5image7contentACyAJq_GAA18LocalizedStringKeyV_21DeveloperToolsSupport0H8ResourceVq_yXEtcfC closure 5 6 1 -1
        $s7SwiftUI12MenuBarExtraVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_5image7contentACyAJq_GAA18LocalizedStringKeyV_SSq_yXEtcfC closure 6 7 1 -1
        $s7SwiftUI12MenuBarExtraVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_5image7contentACyAJq_Gqd___21DeveloperToolsSupport0H8ResourceVq_yXEtcSyRd__lufC closure 2 3 0 -1
        $s7SwiftUI12MenuBarExtraVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_5image7contentACyAJq_Gqd___SSq_yXEtcSyRd__lufC closure 3 4 0 -1
        $s7SwiftUI13DocumentGroupVA2A013ReferenceFileC0RzrlE03newC06editorACyxq_Gxyc_q_AA0efC13ConfigurationVyxGctcfC closure 2 3 0 -1
        $s7SwiftUI13DocumentGroupVA2A04FileC0RzrlE03newC06editorACyxq_GxyXA_q_AA0eC13ConfigurationVyxGctcfC closure 2 3 0 -1
        $s7SwiftUI13DocumentGroupVA2A04FileC0RzrlE7viewing6viewerACyxq_Gxm_q_AA0eC13ConfigurationVyxGctcfC closure 1 2 0 -1
        $s7SwiftUI6ButtonV4role6action5labelACyxGAA0C4RoleVSg_yycxyXEtcfC action 1 2 0 -1
        $s7SwiftUI6ButtonV6action5labelACyxGyyc_xyXEtcfC action 0 1 0 -1
        $s7SwiftUI6ButtonVA2A07DefaultC5LabelVRszrlE4role6actionACyAEGAA0C4RoleV_yyctcfC action 1 2 0 -1
        $s7SwiftUI6ButtonVA2A4TextVRszrlE_4role6actionACyAEGAA18LocalizedStringKeyV_AA0C4RoleVSgyyctcfC action 5 6 1 -1
        $s7SwiftUI6ButtonVA2A4TextVRszrlE_4role6actionACyAEGqd___AA0C4RoleVSgyyctcSyRd__lufC action 2 3 0 -1
        $s7SwiftUI6ButtonVA2A4TextVRszrlE_6actionACyAEGAA18LocalizedStringKeyV_yyctcfC action 4 5 1 -1
        $s7SwiftUI6ButtonVA2A4TextVRszrlE_6actionACyAEGqd___yyctcSyRd__lufC action 1 2 0 -1
        $s7SwiftUI6ButtonVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_5image4role6actionACyAJGAA18LocalizedStringKeyV_21DeveloperToolsSupport0F8ResourceVAA0C4RoleVSgyyctcfC action 6 7 1 -1
        $s7SwiftUI6ButtonVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_5image4role6actionACyAJGqd___21DeveloperToolsSupport0F8ResourceVAA0C4RoleVSgyyctcSyRd__lufC action 3 4 0 -1
        $s7SwiftUI6ButtonVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_5image6actionACyAJGAA18LocalizedStringKeyV_21DeveloperToolsSupport0F8ResourceVyyctcfC action 5 6 1 -1
        $s7SwiftUI6ButtonVA2A5LabelVyAA4TextVAA5ImageVGRszrlE_5image6actionACyAJGqd___21DeveloperToolsSupport0F8ResourceVyyctcSyRd__lufC action 2 3 0 -1
        $s7SwiftUI6WindowV_2id7contentACyxGAA18LocalizedStringKeyV_SSxyXEtcfC closure 6 7 1 4
        $s7SwiftUI6WindowV_2id7contentACyxGAA4TextV_SSxyXEtcfC closure 6 7 0 4
        $s7SwiftUI6WindowV_2id7contentACyxGqd___SSxyXEtcSyRd__lufC closure 3 4 0 1
        $s7SwiftUI8SettingsV7contentACyxGxyXE_tcfC closure 0 1 0 -1
        """#
}
