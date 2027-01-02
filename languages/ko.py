"""Korean language pack."""

LANGUAGE = {"code": "ko", "label": "한국어", "aliases": ("ko-kr",), "fallbacks": ("en",)}
TEXTS = {
    'web': {
        'loading': '불러오는 중',
        'notice_html': '<strong>이용 안내</strong><br>JiETNG는 개인이 운영하는 비공식 서비스입니다. 계정 연동 시 기록을 동기화하기 위해 '
        '로그인 정보를 저장합니다. 원하지 않는 경우 가져오기 전용 방식을 선택하세요.',
        'error': {'title': '오류', 'fallback_message': '요청을 처리하지 못했습니다.'},
        'unbind': {
            'title': '계정 연동 해제',
            'lead': '연동을 해제할 게임 계정을 확인해 주세요.',
            'type': '유형',
            'account': 'SEGA 계정',
            'server': '서버',
            'warning': 'SEGA 연동을 해제하고 JiETNG에 저장된 게임 프로필, 모든 점수, 최근 플레이 기록과 Rating 기록을 영구 삭제합니다. JiETNG 로그인 상태, 가져오기 토큰과 앱 접근 권한은 유지됩니다.',
            'submit': '연동 해제',
        },
        'success': {
            'titles': {
                'settings': '설정 저장 완료',
                'import_token': '가져오기 토큰 생성 완료',
                'unbind': '연동 해제 완료',
                'rebind': '변경 완료',
                'bind': '계정 연동 완료',
            },
            'descriptions': {
                'settings': '설정을 저장했습니다.',
                'import_token': '북마클릿에 토큰을 저장하세요. 첫 번째 기록을 가져오면 프로필이 표시됩니다.',
                'unbind': '게임 연동을 해제하고 JiETNG에 저장된 게임 프로필과 점수를 삭제했습니다.',
                'rebind': '계정 설정을 업데이트했습니다.',
                'bind': 'JiETNG에 계정을 연동했습니다.',
            },
            'token': {'shown_once': '토큰은 한 번만 표시됩니다', 'copy': '토큰 복사', 'copied': '복사 완료'},
        },
        'bind': {
            'pageTitle': 'SEGA 계정 연동 | JiETNG',
            'pageTitleRebind': '계정 설정 변경 | JiETNG',
            'heading': 'SEGA 계정 연동',
            'headingRebind': '계정 설정 변경',
            'labelSegaid': 'SEGA ID',
            'labelPassword': 'SEGA 비밀번호',
            'labelVersion': '버전',
            'optJp': '일본판',
            'optIntl': '해외판',
            'labelTimezone': '시간대',
            'labelLanguage': '언어',
            'languagePlatformHint': '외부 서비스에는 언어 설정이 적용되지 않을 수 있습니다.',
            'labelBindType': '연동 방식',
            'optBindSega': 'SEGA ID',
            'optBindImport': '가져오기 전용',
            'bindTypeImportHelp': 'SEGA 로그인 정보를 저장하지 않고 외부 도구에서 기록을 업로드합니다.',
            'submitBtn': '연동',
            'submitBtnImport': '토큰 생성',
            'submitBtnRebind': '변경',
            'noticeTitle': '이용 안내',
            'aimeModalTitle': 'Aime 선택',
            'aimeConfirm': '확인',
            'aimeFallbackName': 'Aime 계정',
            'ratingLabel': 'Rating',
            'trophyLabel': '칭호',
            'accountListError': '계정 목록을 불러오지 못했습니다.',
        },
        'bind_notice_html': 'JiETNG는 개인이 운영하는 비공식 서비스입니다. 동기화를 위해 SEGA 로그인 정보를 저장합니다. 저장하지 않으려면 가져오기 '
        '전용 방식을 선택하세요.',
        'settings': {
            'pageTitle': '설정 | JiETNG',
            'heading': '설정',
            'labelLanguage': '언어',
            'languagePlatformHint': '외부 서비스에는 언어 설정이 적용되지 않을 수 있습니다.',
            'labelTimezone': '시간대',
            'skinSection': '스킨 및 배경',
            'labelSkin': '스킨',
            'skinUsesBackground': '배경 이미지 사용',
            'skinNoBackground': '배경 이미지 미사용',
            'skinBackgroundHint': '배경의 흐림과 밝기를 조절할 수 있어요.',
            'skinNoBackgroundHint': '단색 배경을 사용하며 선택한 이미지는 유지됩니다.',
            'labelBgEnabled': '배경 이미지',
            'privacyPanelTitle': '개인정보 설정',
            'rankingPanelTitle': '랭킹 설정',
            'labelMentionScoreQuery': "다른 사용자의 기록 조회 허용",
            'metaMentionScoreQuery': "다른 사용자가 LINE, QQ, Discord에서 내 기록과 달성 현황을 조회할 수 있습니다. JiETNG 친구는 웹에서 내 Best 50을 볼 수 있습니다.",
            'labelGlobalRanking': '전체 랭킹 참여',
            'metaGlobalRanking': '다른 플레이어가 전체 랭킹에서 내 순위를 볼 수 있습니다.',
            'labelBgBlur': '배경 흐림',
            'labelBgOverlay': '배경 투명도',
            'bgHint': '선택하지 않으면 무작위 배경이 표시됩니다.',
            'sectionCustomBg': '사용자 배경',
            'customBgHint': '배경 이미지를 최대 두 장까지 업로드할 수 있습니다. 한 장당 최대 5MB입니다.',
            'labelCustomBg': '이미지 선택',
            'uploadSub': 'PNG / JPG / JPEG / WebP (최대 5MB)',
            'uploadBtn': '업로드',
            'uploadFailed': '업로드하지 못했습니다.',
            'deleteCustomBgBtn': '삭제',
            'deleteCustomBgConfirm': '사용자 배경을 삭제할까요?',
            'deleteAllCustomBgBtn': '모두 삭제',
            'deleteAllCustomBgConfirm': '모든 사용자 배경을 삭제할까요?',
            'submitBtn': '저장',
            'importTokenTitle': '기록 가져오기 토큰',
            'importTokenHelp': '외부 도구에서 처리한 JSON 기록을 업로드할 때 사용합니다. 다른 사람과 공유하지 마세요.',
            'importTokenCreate': '토큰 생성',
            'importTokenNoteLabel': '토큰 이름',
            'importTokenNotePlaceholder': '예시 도구',
            'importTokenNoteRequired': '토큰 이름을 입력하세요.',
            'importTokenResultTitle': '토큰 (한 번만 표시)',
            'importTokenCopy': '복사',
            'importTokenCopied': '복사 완료',
            'importTokenEmpty': '토큰이 없습니다.',
            'importTokenRevoke': '폐기',
            'importTokenRevoked': '폐기됨',
            'importTokenDelete': '삭제',
            'importTokenCreateError': '토큰을 생성하지 못했습니다.',
            'importTokenRevokeConfirm': '이 토큰을 폐기할까요?',
            'importTokenRevokeError': '폐기하지 못했습니다.',
            'importTokenDeleteConfirm': '폐기한 토큰을 삭제할까요?',
            'importTokenDeleteError': '삭제하지 못했습니다.',
        },
    },
    'message_manager': {
        'help_ui': {
            'b_subtitle': '베스트 / 전체 / 특수 기록',
            'b_title': 'B 시리즈 기록 이미지',
            'catalog_subtitle': '자세한 사용법은 명령어 뒤에 -help를 붙여 확인하세요.',
            'catalog_title': '명령어 목록',
            'categories': '분류',
            'command': '명령어',
            'default_purpose': '이 명령어의 도움말을 표시합니다.',
            'detail_hint': '자세한 도움말',
            'docs_button': '도움말 문서',
            'examples': '예시',
            'function': '기능',
            'help_title': '명령어 도움말',
            'modes': '모드',
            'none': '없음',
            'notes': '참고',
            'params': '매개변수',
            'usage': '사용법',
        },
        'score_recognition': {
            'break_detail': 'BREAK 상세',
            'break_detail_source_multiple': '계산 가능한 {count}개 중 가장 유력한 결과',
            'break_detail_source_single': '계산으로 확인한 유일한 결과',
            'break_row_source_multiple': 'BREAK 판정 조합이 {count}개 있습니다.',
            'breakdown': '판정',
            'calc_corrected': '계산 결과에 따라 자동으로 보정했습니다.',
            'calc_consistent_unverified': '계산값이 달성률과 일치하지만 검증되지 않았습니다.',
            'calc_incomplete': '계산값은 일치하지만 판정 정보가 부족합니다.',
            'calc_inferred': '달성률을 바탕으로 BREAK를 추정했습니다.',
            'calc_mismatch': '계산값과 달성률이 일치하지 않습니다.',
            'calc_uncertain': '계산값이 일치하지 않아 정확한 판정을 결정할 수 없습니다.',
            'calc_validated': '달성률과 판정을 확인했습니다.',
            'compact_fix': 'BREAK 수정',
            'constant': '상수',
            'difficulty_undetermined': '미확정',
            'copy_fix': '수정 명령어 복사',
            'empty': '판정 상세 정보가 없습니다.',
            'loss_detail': '판정 상세',
            'manual_fix': '직접 수정',
            'manual_fix_hint': '명령어를 복사해 잘못된 값을 수정하세요.',
            'status': '상태',
            'title': '판정 상세',
            'validated': 'MISS 검증 완료',
        },
        'service_status': {
            'queue': '대기열',
            'idle': '대기 중인 작업 없음',
            'waiting': '대기 중\u3000이미지 {images} · 네트워크 {web}',
            'units': '일 시간 분',
            'just_started': '1분 미만',
            'songs': '수록곡',
            'updated': '곡 목록 업데이트',
            'summary': '요약',
            'tasks_today': '오늘 처리한 작업',
            'title': 'JiETNG 서비스 상태',
            'uptime': '가동 시간',
        },
        'help_details': {
            'ab50_allb50_ab35_allb35': 'ab50 / allb50, ab35 / allb35',
            'account_and_system': '계정 및 시스템',
            'achievement_one_value_is_a_lower_bound_two_values_are_a_range': '달성률 '
            '값 '
            '한 '
            '개는 '
            '하한, '
            '두 '
            '개는 '
            '범위입니다.',
            'ap50_fdx50_r50_rct50_idlb50_s50_sun50': 'ap50, fdx50, r50 / rct50, idlb50, s50 / sun50',
            'b50_best50_b40_best40_b35_best35_b15_best15': 'b50 / best50, b40 '
            '/ best40, b35 / '
            'best35, b15 / '
            'best15',
            'best_all_best_recent_and_special_score_images': '베스트, 전체, 최근 및 특수 기록 이미지',
            'binding_settings_profile_sync_export_and_status': '연동, 설정, 프로필, 동기화, 내보내기, 상태',
            'chart_rating_one_value_is_exact_two_values_are_a_range': '채보 '
            'Rating '
            '값 한 개는 '
            '정확한 값, '
            '두 개는 '
            '범위입니다.',
            'chart_type_supports_dx_and_std_multiple_values_are_allowed': '채보 '
            '유형은 '
            'dx, '
            'std를 '
            '지원하며 '
            '여러 '
            '개 '
            '선택할 '
            '수 '
            '있습니다.',
            'commands_that_need_arguments_also_show_help_when_sent_without_ar': '인수가 '
            '필요한 '
            '명령어를 '
            '단독으로 '
            '보내면 '
            '도움말이 '
            '표시됩니다.',
            'data_required': '필요한 데이터',
            'difficulty_supports_bas_adv_exp_mas_rem_or_full_names_multiple_v': '난이도는 '
            'bas, '
            'adv, '
            'exp, '
            'mas, '
            'rem '
            '또는 '
            '전체 '
            '이름으로 '
            '여러 '
            '개 '
            '선택할 '
            '수 '
            '있습니다.',
            'display_multiplier_capped_at_2_5': '표시 배율은 최대 2.5배입니다.',
            'dx_stars_one_value_is_exact_two_values_are_a_range': 'DX 별 개수 한 '
            '개는 정확한 값, '
            '두 개는 '
            '범위입니다.',
            'friend_list_and_friend_record_lookup': '친구 목록 및 기록 조회',
            'generate_best_all_best_special_score_images_with_optional_filter': '필터를 '
            '적용해 '
            '베스트, '
            '전체 '
            '및 '
            '특수 '
            '기록 '
            '이미지를 '
            '생성합니다.',
            'level_lists_constant_lists_plate_completion_and_target_progress': '레벨별 '
            '목록, '
            '상수표, '
            '플레이트 '
            '달성 '
            '및 '
            '목표 '
            '진행도',
            'level_or_constant_one_value_is_exact_two_values_are_a_range': '레벨 '
            '또는 '
            '상수 '
            '한 '
            '개는 '
            '정확한 '
            '값, '
            '두 '
            '개는 '
            '범위입니다.',
            'line_mentions_can_query_registered_users_self_only_commands_do_n': 'LINE '
            '멘션으로 '
            '등록된 '
            '사용자를 '
            '조회할 '
            '수 '
            '있습니다. '
            '본인 '
            '전용 '
            '명령어는 '
            '제외됩니다.',
            'lists_and_progress': '목록 및 목표',
            'missing_arguments': '인수 누락',
            'next_version_preview_using_the_next_rating_structure': '다음 버전 Rating 구성으로 미리 봅니다.',
            'page_number_starting_from_1': '페이지 번호는 1부터 시작합니다.',
            'querying_others': '다른 플레이어 조회',
            'ranking_rating_breakdown_note_scoring_and_utility_commands': '랭킹, '
            'Rating '
            '분석, '
            '노트 '
            '배점 '
            '및 '
            '도구',
            'requires_a_linked_account_with_maimai_update_completed_or_data_i': '계정을 '
            '연동하고 '
            'maimai '
            'update를 '
            '실행하거나 '
            '기록을 '
            '가져오세요.',
            'score_images': '기록 이미지',
            'search': '검색',
            'search_by_artist_designer_bpm_or_random_conditions': '아티스트, 채보 '
            '제작자, BPM, '
            '무작위 조건으로 '
            '검색',
            'send_b50_help_artist_help_bpm_help_and_similar_forms_for_full_us': 'b50-help, '
            'artist-help, '
            'bpm-help '
            '등으로 '
            '사용법을 '
            '확인하세요.',
            'single_command': '개별 명령어',
            'social': '소셜',
            'song_details_score_image_recognition_single_song_records_and_son': '곡 '
            '정보, '
            '기록 '
            '이미지 '
            '인식, '
            '곡별 '
            '기록 '
            '및 '
            '목록',
            'songs_and_records': '곡 및 기록',
            'tools': '도구',
            'version_names_multiple_values_are_allowed_is_treated_as_plus_and': '버전 '
            '이름을 '
            '여러 '
            '개 '
            '지정할 '
            '수 '
            '있습니다. '
            '+는 '
            'PLUS로 '
            '처리됩니다.',
            'without_values_sort_by_dx_score_with_values_filter_dx_score_perc': '값이 '
            '없으면 '
            'DX '
            '점수순으로 '
            '정렬하고 '
            '값이 '
            '있으면 '
            'DX '
            '점수 '
            '비율로 '
            '필터링합니다.',
        },
        'button_labels': {'uri': '자세히 보기', 'message': '사용해 보기'},
        'vote_labels': {'support': '찬성', 'oppose': '반대'},
        'search_titles': {'song': '곡 검색 결과 ({count})', 'record': '기록 검색 결과 ({count})'},
        'rating_chart_title': '{level} Rating 표',
        'song_unit': '곡',
    },
    'main': {
        'account_already_bound': '이미 SEGA 계정이 연결되어 있습니다. 계정 설정에서 연결을 변경할 수 있습니다.',
        'account_not_linked': '연동된 계정이 없습니다.',
        'already_linked_title': '이미 연동됨',
        'login_rate_limited': '일본판 로그인 횟수 제한에 도달했습니다. 잠시 후 다시 시도하세요.',
        'candidates_failed': '계정 목록을 불러오지 못했습니다.',
        'constant_out_of_range': '상수 {level}은 허용 범위를 벗어났습니다.',
        'constant_precision': '상수 {level}의 소수 자릿수를 확인하세요.',
        'correction_format_body': 'fix-ocr 명령어와 6줄의 판정 값을 총 7줄로 보내세요.',
        'correction_format_title': '수정 형식 오류',
        'fields_required': '모든 항목을 입력하세요.',
        'invalid_constant': '올바른 상수를 입력하세요.',
        'invalid_credentials': 'SEGA ID 또는 비밀번호가 올바르지 않습니다.',
        'maintenance': '공식 사이트 점검 중입니다.',
        'maimai_service_busy_body': 'maimai 서버가 혼잡합니다. 잠시 후 다시 시도하세요.',
        'no_linked_account': '연동된 계정이 없습니다.',
        'not_linked_title': '미연동',
        'private_chat_title': '개인 채팅에서 사용하세요',
        'query_failed_title': '조회 실패',
        'recognition_failed_body': '기록을 인식하지 못했습니다. 결과 화면 전체가 선명하게 보이는 이미지로 다시 시도해 주세요.',
        'recognition_failed_title': '인식 실패',
        'score_image_unavailable_title': '원본 이미지를 가져올 수 없습니다',
        'score_image_unavailable_body': '이미지 보관 기간이 지났을 수 있습니다. {retry}',
        'score_image_download_title': '이미지를 다운로드하지 못했습니다',
        'score_image_download_body': '잠시 후 다시 시도해 주세요. 계속 실패하면 {retry}',
        'score_image_too_large_title': '이미지가 너무 큽니다',
        'score_image_too_large_body': '이미지를 {size} MB 이하로 줄여 주세요. {retry}',
        'score_image_invalid_title': '이미지를 열 수 없습니다',
        'score_image_invalid_body': 'JPG, PNG 또는 WebP 형식의 결과 이미지를 사용해 주세요. {retry}',
        'score_image_result_title': '결과를 생성하지 못했습니다',
        'score_image_result_body': '이미지를 읽었습니다. 잠시 후 다시 시도해 주세요.',
        'score_retry_reply': '이미지를 다시 보내고 새 이미지에 ‘{command_text}’로 답장해 주세요.',
        'score_retry_attach': '이미지를 첨부해 ‘{command_text}’ 명령을 다시 보내 주세요.',
        'score_retry_group': '봇을 멘션하고 ‘{command_text}’ 명령과 이미지를 함께 보내 주세요.',
        'score_retry_discord': '/ocr 명령에 이미지를 첨부해 다시 보내 주세요.',
        'ocr_image_required_title': '결과 이미지 대기 중',
        'ocr_image_required_body': '30초 안에 결과 이미지를 보내세요. {command_text} 명령을 다시 보낼 필요는 없습니다. 이미지를 먼저 보낸 뒤 30초 안에 {command_text} 명령을 보내도 됩니다.',
        'ocr_image_group_body': '30초 안에 봇을 멘션하고 결과 이미지를 보내세요. {command_text} 명령을 다시 보낼 필요는 없습니다. 봇을 멘션해 이미지를 먼저 보낸 뒤 30초 안에 {command_text} 명령을 보내도 됩니다.',
        'score_image_required_body': '기록 이미지에 {command_text} 명령어로 답장하세요.',
        'score_image_required_title': '기록 이미지 필요',
        'sega_id_immutable': '연동한 SEGA ID는 변경할 수 없습니다.',
        'token_invalid': '유효하지 않은 토큰입니다.',
        'token_missing': '토큰이 없습니다.',
        'unbind_token_invalid': '유효하지 않은 링크입니다. 계정 설정을 다시 열어 주세요.',
        'vote_success': '투표해 주셔서 감사합니다! 찬성 {support_count}표 ({support_percent:.1f}%), 반대 '
        '{oppose_count}표 ({oppose_percent:.1f}%)',
    },
    'command_help': {
        'bind': 'bind\n이 클라이언트와 게임 계정을 연동합니다. 연동 관리는 settings를 사용하세요.',
        'calc_notes': '명령어 calc <tap> <hold> <slide> [touch] <break>\n노트별 배점과 허용 오차를 계산합니다.',
        'export': '명령어 export <json|xml>\n기록을 JSON 또는 XML 파일로 내보냅니다.',
        'friend_list': '명령어 friends\n친구 목록과 친구 기록을 확인합니다.',
        'level_rank_list': '레벨 및 카테고리별 채보 목록\nlv 13+\nlv touhou\n11–15 · vocaloid / popani / touhou / gekichu / game / maimai',
        'level_rank_progress': '명령어 prog <level or category> <rank> [-uc|-up|-c]\n'
        '목표 랭크 진행도를 확인합니다.',
        'level_records': '명령어 records <level or constant> [page]\n레벨 또는 상수별 기록을 표시합니다.',
        'maimai_update': '명령어 maimai update\n연동한 게임 계정에서 최신 기록을 가져옵니다.',
        'plate': '명령어 plate <plate title> [-uc|-up|-c]\n플레이트 달성 현황을 확인합니다.',
        'random_song': '명령어 random [condition]\n조건에 맞는 곡을 무작위로 선택합니다.',
        'ranking': '명령어 rank [jp|intl]\n서버별 랭킹을 표시합니다.',
        'rc': '명령어 rc <constant>\n지정한 상수의 Rating 표를 확인합니다.',
        'refreshmenu': '명령어 refreshmenu\n리치 메뉴를 다시 연결합니다.',
        'score_recognition': 'ocr [-details]\nocr 명령 전후 30초 이내에 결과 이미지를 보내거나 이미지에 ocr로 답장하세요. -details를 추가하면 판정 내역을 표시합니다. 검증에 실패하면 fix-ocr 양식을 수정하여 보내세요.',
        'search_by_artist': '명령어 artist <keyword> [page]\n아티스트 이름으로 검색합니다.',
        'search_by_bpm': '명령어 bpm <BPM or range> [page]\nBPM 값 또는 범위로 검색합니다.',
        'search_by_designer': '명령어 designer <keyword> [page]\n채보 제작자 이름으로 검색합니다.',
        'settings': 'settings\n계정 설정에서 환경 설정을 조정하거나 게임 연동을 변경 또는 해제할 수 있어요.',
        'song_info': '명령어 info [<song>]\n곡의 상세 정보를 확인합니다.',
        'song_record': '명령어 record [<song>]\n한 곡의 플레이 기록을 조회합니다.',
        'recent': 'recent\n최근 플레이',
        'song': 'song L9\n제목 검색',
        'friend_rcd': 'fr 12345654321\n친구 기록',
        'notice': 'notice\n최신 공지',
        'status': '명령어 status\n봇의 서비스 상태를 확인합니다.',
        'version_songs': '명령어 ver <version>\n버전별 수록곡을 확인합니다.',
    },
    'messages': {
        'access_error_text': '현재 요청이 많습니다. 잠시 후 다시 시도해 주세요.',
        'already_bound_text': '이미 SEGA 계정이 연결되어 있습니다. 계정 설정에서 연결을 변경할 수 있습니다.',
        'bind_group_warning_text': 'bind는 개인 채팅에서만 사용할 수 있습니다.',
        'calc_button_text': '노트 계산',
        'calc_flex_text': {
            'alt_multi': '노트 계산 결과',
            'alt_single': '노트 계산 결과',
            'max_tap_great': 'TAP GREAT 최대 {count}개',
            'subtitle': '노트 계산',
            'title_distribution': '노트 분포',
        },
        'cannot_do_for_others_text': '본인만 사용할 수 있는 명령어입니다.',
        'dxdata_current_stats_text': '현재 {songs}곡, 채보 {sheets}개',
        'dxdata_fetch_failed_text': '데이터를 가져오지 못했습니다.',
        'dxdata_first_update_text': '첫 업데이트 완료',
        'dxdata_initial_stats_sheets_text': '채보 {count}개',
        'dxdata_initial_stats_songs_text': '수록곡 {count}곡',
        'dxdata_last_update_text': '마지막 업데이트 {timestamp}',
        'dxdata_new_sheets_text': '추가된 채보 {count}개',
        'dxdata_new_songs_text': '추가된 곡 {count}곡',
        'dxdata_no_new_sheets_text': '추가된 채보가 없습니다.',
        'dxdata_no_new_songs_text': '추가된 곡이 없습니다.',
        'dxdata_parse_failed_text': '데이터를 읽지 못했습니다.',
        'dxdata_sheets_decreased_text': '채보 {count}개 감소',
        'dxdata_songs_decreased_text': '수록곡 {count}곡 감소',
        'dxdata_update_success_text': '곡 데이터 업데이트 완료',
        'export_alt_text': '기록 내보내기',
        'export_empty_text': '내보낼 기록이 없습니다. 먼저 동기화하거나 가져와 주세요.',
        'export_failed_text': '기록을 내보내지 못했습니다.',
        'export_flex_button_text': '다운로드',
        'export_flex_copy_button_text': '링크 복사',
        'export_flex_footnote_text': '{ttl} 후 링크가 만료됩니다.',
        'export_flex_summary_text': '베스트 {best}개 · 최근 {recent}개 · {fmt} · {size_kb} KB',
        'export_flex_title_text': '기록 내보내기',
        'friend_error_text': '게임 친구가 없습니다.',
        'friend_list_alt_text': '게임 친구',
        'friend_rcd_error_text': '선택한 친구의 기록을 조회할 수 없습니다.',
        'friend_rcd_group_warning_text': '친구 기록은 개인 채팅에서만 확인할 수 있습니다.',
        'friend_recent_unavailable': '게임 친구의 최근 플레이 기록은 조회할 수 없습니다. fr 친구코드 b50으로 최고 기록을 확인하세요.',
        'sync_incomplete': '게임 데이터를 모두 가져오지 못해 이전 데이터를 유지했습니다. 잠시 후 다시 시도하세요.',
        'friend_rcd_text': '{name}님의 기록',
        'info_error_text': '플레이어 정보가 없습니다. 먼저 기록을 동기화해 주세요.',
        'input_error_text': '명령어를 인식할 수 없습니다. help를 보내 사용법과 예시를 확인해 주세요.',
        'level_not_supported_text': '지원하지 않는 레벨입니다.',
        'level_record_not_found_text': '레벨 {level}의 {page}페이지에 기록이 없습니다.',
        'level_record_page_hint_text': '{page}페이지',
        'maintenance_error_text': '게임 서비스 점검 중입니다. 점검이 끝난 후 다시 시도해 주세요.',
        'mention_error_text': '이 플레이어는 게임 계정을 연결하지 않았습니다.',
        'mention_not_allowed_text': '이 플레이어의 기록은 비공개입니다.',
        'mention_no_matching_data_text': '이 플레이어의 기록 중 조건에 맞는 항목이 없습니다.',
        'mention_record_error_text': '이 플레이어의 기록이 없습니다.',
        'nearby_stores_alt_text': '주변 maimai 매장',
        'no_matching_data_text': '조건에 맞는 기록이 없습니다.',
        'notice_header_text': '공지사항',
        'plate_error_text': '플레이트를 찾을 수 없습니다.',
        'private_info_group_warning_text': '개인 정보는 개인 채팅에서만 확인할 수 있습니다.',
        'quick_reply_labels': {
            'account_bind': '계정 연동',
            'all_best_50': 'All Best 50',
            'maimai_update': 'maimai update',
            'recent_50': '최근 50곡',
            'retry': '다시 시도',
            'support': '지원',
        },
        'ranking_alt_text': 'Rating 랭킹',
        'ranking_no_data_text': '랭킹 데이터가 없습니다.',
        'ranking_title_text': 'Rating 랭킹',
        'rate_limit_msg_text': '요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.',
        'rebind_button_text': '연동 변경',
        'rebind_description_text': '비밀번호와 연동 정보를 변경합니다.',
        'rebind_group_warning_text': 'rebind는 개인 채팅에서만 사용할 수 있습니다.',
        'rebind_not_bound_text': '연동된 SEGA 계정이 없습니다.',
        'rebind_title_alt_text': '연동 변경',
        'record_error_text': '기록이 없습니다. 먼저 기록을 동기화하거나 가져와 주세요.',
        'search_group_warning_text': 'artist, designer, bpm은 개인 채팅에서 사용하세요.',
        'sega_bind_alt_text': 'SEGA 계정 연동',
        'sega_bind_button_text': '연동 시작',
        'sega_bind_description_text': 'SEGA 계정을 연결하면 플레이어 정보와 기록을 동기화할 수 있습니다.',
        'sega_bind_title_text': 'SEGA 계정 연동',
        'segaid_error_text': 'SEGA 계정이 연결되지 않았습니다. 계정을 연결하면 기록을 동기화하고 조회할 수 있습니다.',
        'sega_auth_error_text': 'SEGA 로그인에 실패했습니다. 계정 설정에서 지역, SEGA ID, 비밀번호를 확인해 주세요.',
        'settings_button_text': '설정 열기',
        'settings_description_text': '시간대, 언어, 배경 및 개인정보를 설정합니다.',
        'settings_group_warning_text': 'settings는 개인 채팅에서만 사용할 수 있습니다.',
        'settings_title_alt_text': '개인 설정',
        'song_error_text': '조건에 맞는 곡이 없습니다.',
        'song_info_alt_text': '곡 정보',
        'song_record_alt_text': '곡별 기록',
        'store_error_text': '근처에 매장이 없습니다. 위치 정보를 확인해 주세요.',
        'system_error_text': '요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.',
        'unbind_button_text': '연동 해제',
        'unbind_description_text': '삭제할 계정과 기록을 확인하고 연동을 해제합니다.',
        'unbind_group_warning_text': 'unbind는 개인 채팅에서만 사용할 수 있습니다.',
        'unbind_title_alt_text': '계정 연동 해제',
        'update_result_flex_text': {
            'alt_text_error': '기록 업데이트 실패',
            'alt_text_success': '기록 업데이트 완료',
            'elapsed_time_label': '소요 시간',
            'failed': '실패',
            'status_best_records': '베스트 기록',
            'status_label': '업데이트 실패 항목',
            'status_recent_records': '최근 기록',
            'status_user_info': '플레이어 정보',
            'summary_section': '요약',
            'title_error': '기록 업데이트 실패',
            'title_success': '기록 업데이트 완료',
            'update_time_label': '업데이트 시각',
        },
        'user_info_flex_text': {
            'account_section': '계정',
            'alt_text': '사용자 정보',
            'copy_id': 'ID 복사',
            'intl_server': '해외판',
            'jp_server': '일본판',
            'lang_en': '영어',
            'lang_ja': '일본어',
            'lang_zh': '중국어',
            'language_label': '언어',
            'last_update_label': '마지막 업데이트',
            'name_label': '플레이어 이름',
            'not_bound': '미연동',
            'password_label': '비밀번호',
            'profile_section': '플레이어 정보',
            'rating_label': 'Rating',
            'sega_id_label': 'SEGA ID',
            'server_label': '서버',
            'settings_section': '설정',
            'title': '사용자 정보',
            'user_id_label': 'JiETNG ID',
        },
        'version_error_text': '버전을 찾을 수 없습니다.',
        'view_info_button_text': '곡 정보 보기',
        'view_record_button_text': '기록 보기',
    },
    'images': {
        'crop': {
            'title': '인식 결과',
            'subtitle': '곡명과 판정을 확인하세요.',
            'main_title': '곡명',
            'main_achievement': '달성률',
            'sub_judgement_table': '판정 표',
        },
        'score': {
            'analysis_title': '점수 분석',
            'type': '유형',
            'subtitle': '판정별 손실',
            'judgement': '판정',
            'loss': '판정 상세',
            'break': 'BREAK 상세',
            'empty': '판정 정보가 없습니다.',
            'distribution': '판정 분포',
            'cell_legend': '개수 / 합계',
            'verified': '검증 완료',
            'check_required': '확인 필요',
            'difficulty_undetermined': '미확정',
            'metadata_undetermined': '채보 미확정',
            'validation_note': '일부 결과는 확인이 필요합니다.',
            'common_total': '일반 노트 합계',
            'break_total': 'BREAK 합계',
        },
        'records': {
            'best_slot': '베스트 슬롯',
            'heading': '플레이 기록',
            'tracks': '곡',
            'play_count': '플레이 횟수',
            'avg_level': '평균 레벨',
            'avg_achievement': '평균 달성률',
            'avg_rating': '평균 Rating',
        },
        'progress': {
            'completed': '달성',
            'incomplete': '미달성',
            'unplayed': '미플레이',
            'total': '합계',
            'progress_suffix': '목표',
            'level_list_suffix': '레벨 목록',
        },
        'song': {
            'note_loss': {
                'type': '유형',
                'title': '판정',
                'unit': '달성률',
                'count': '개수',
                'tolerance': 'TAP GREAT 허용 수',
                'max_tap': 'TAP GREAT 최대 {count}개',
            },
            'notes_title': '노트 분포',
            'rating_title': '채보 제작자',
            'rating_note': '달성률별 Rating',
            'records': '플레이 기록',
            'unplayed': '미플레이',
            'artist': '아티스트',
            'category': '분류',
            'bpm': 'BPM',
            'version': '버전',
            'unknown_title': '알 수 없는 곡',
            'unknown_artist': '알 수 없는 아티스트',
            'unknown_category': '기타',
            'headers': {
                'chart_type': '난이도',
                'level': '레벨',
                'designer': '채보 제작자',
                'total': '합계',
                'tap': 'TAP',
                'hold': 'HOLD',
                'slide': 'SLIDE',
                'touch': 'TOUCH',
                'break': 'BREAK',
                'jp': 'JP',
                'intl': 'INTL',
                'usa': 'USA',
            },
        },
    },
}
# BEGIN COMMAND HELP# END COMMAND HELP
