"""Unit tests for media_dl CLI helpers."""

import unittest

from media_dl.downloader import (
    _build_canonical_url,
    _clean_title_and_desc,
    _extract_video_id,
    detect_platform,
    extract_url,
)


class MediaDLHelperTests(unittest.TestCase):
    def test_extract_url_from_share_texts(self):
        self.assertEqual(
            extract_url("🇭🇰内地人买港险入门！ https://xhslink.com/o/5V1bJFz1Wqw 戳【小红书】"),
            "https://xhslink.com/o/5V1bJFz1Wqw",
        )
        self.assertEqual(
            extract_url("2.87 复制打开抖音 https://v.douyin.com/ks4r5DVDzws/ 01/17"),
            "https://v.douyin.com/ks4r5DVDzws/",
        )
        self.assertIsNone(extract_url("纯文本没有链接"))

    def test_detect_platform(self):
        self.assertEqual(detect_platform("https://v.douyin.com/ks4r5DVDzws/"), "dy")
        self.assertEqual(
            detect_platform("https://www.douyin.com/user/abc/search/x?modal_id=7686035881047657737&type=video"),
            "dy",
        )
        self.assertEqual(detect_platform("https://xhslink.com/o/5V1bJFz1Wqw"), "xhs")
        self.assertEqual(detect_platform("https://xhslink.cn/o/4nzjSXf1TBd"), "xhs")
        self.assertEqual(detect_platform("https://www.xiaohongshu.com/explore/6b135f72000000000f03263a"), "xhs")
        self.assertEqual(detect_platform("https://weixin.qq.com/sph/ABEbBdEvL6"), "sph")
        self.assertIsNone(detect_platform("https://www.youtube.com/watch?v=123"))

    def test_extract_video_id_and_canonical_url(self):
        dy_modal = "https://www.douyin.com/user/MS4wLjAB/search/%E9%A3%9E%E4%B9%A6?modal_id=7686035881047657737&type=video"
        vid = _extract_video_id("dy", dy_modal)
        self.assertEqual(vid, "7686035881047657737")
        self.assertEqual(_build_canonical_url("dy", vid, dy_modal), "https://www.douyin.com/video/7686035881047657737")

        xhs_url = "https://www.xiaohongshu.com/discovery/item/69cd0861000000001a033d54?xsec_token=abc&xsec_source=pc_search&foo=bar"
        xid = _extract_video_id("xhs", xhs_url)
        self.assertEqual(xid, "69cd0861000000001a033d54")
        self.assertEqual(
            _build_canonical_url("xhs", xid, xhs_url),
            "https://www.xiaohongshu.com/explore/69cd0861000000001a033d54?xsec_token=abc&xsec_source=pc_search",
        )
        # Preserve original xhslink short URL when provided
        self.assertEqual(
            _build_canonical_url("xhs", xid, xhs_url, source_url="https://xhslink.com/o/5V1bJFz1Wqw"),
            "https://xhslink.com/o/5V1bJFz1Wqw",
        )

        sph_url = "https://weixin.qq.com/sph/ABEbBdEvL6"
        sid = _extract_video_id("sph", sph_url)
        self.assertEqual(sid, "ABEbBdEvL6")
        self.assertEqual(_build_canonical_url("sph", sid, sph_url), "https://weixin.qq.com/sph/ABEbBdEvL6")

    def test_xhs_parser_prefers_stream_with_audio_over_silent_ef5(self):
        from src.parsers.xiaohongshu_parser import XiaohongshuParser

        parser = object.__new__(XiaohongshuParser)
        parser.note_data = {
            "video": {
                "media": {
                    "stream": {
                        "EF4": [
                            {
                                "videoCodec": "EF4",
                                "audioCodec": "aac",
                                "audioChannels": 2,
                                "streamType": 259,
                                "masterUrl": "https://cdn.example.com/ef4_with_audio.mp4",
                            }
                        ],
                        "EF5": [
                            {
                                "videoCodec": "EF5",
                                "audioCodec": None,
                                "audioChannels": 0,
                                "streamType": 3117,
                                "masterUrl": "https://cdn.example.com/ef5_video_only.mp4",
                            }
                        ],
                    }
                }
            }
        }
        self.assertEqual(parser.get_real_video_url(), "https://cdn.example.com/ef4_with_audio.mp4")

    def test_clean_title_falls_back_to_description_first_line(self):
        title, desc = _clean_title_and_desc("", "第一行标题\n第二行详情")
        self.assertEqual(title, "第一行标题")
        self.assertEqual(desc, "第一行标题\n第二行详情")


if __name__ == "__main__":
    unittest.main()
