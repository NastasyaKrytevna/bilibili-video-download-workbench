import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import bili_dl as dl


class Stream(io.BytesIO):
    def __init__(self, data, status, headers):
        super().__init__(data)
        self.status, self.headers = status, headers


class DownloadTests(unittest.TestCase):
    def check_resume(self, first, expected_range):
        with tempfile.TemporaryDirectory() as folder:
            dst = Path(folder) / 'stream'
            Path(str(dst) + '.part').write_bytes(b'oldbytes')
            responses = [first, Stream(b'good', 200, {'Content-Length': '4'})]
            with patch.object(dl, '_open', side_effect=responses) as fetch:
                dl.download(['https://cdn.invalid'], dst, {'Cookie': 'dummy'}, 'offline')
            self.assertEqual(dst.read_bytes(), b'good')
            headers = [call.args[1] for call in fetch.call_args_list]
            self.assertEqual([h.get('Range') for h in headers], expected_range)
            self.assertTrue(all('Cookie' not in h for h in headers))

    def test_unsatisfiable_range_restarts_without_cookie(self):
        self.check_resume(HTTPError('', 416, '', {}, io.BytesIO()), ['bytes=8-', None])

    def test_wrong_offset_restarts(self):
        self.check_resume(Stream(b'x', 206, {'Content-Range':'bytes 3-3/4'}), ['bytes=8-', None])

    def test_api_cookie_not_redirectable(self):
        with patch('urllib.request.build_opener') as opener:
            dl._open(dl.API + '/test', {'Cookie':'dummy'})
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.get_header('Cookie'), 'dummy')
            self.assertNotIn('Cookie', req.headers)


if __name__ == '__main__':
    unittest.main()
