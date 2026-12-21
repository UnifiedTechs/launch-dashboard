import unittest
from urllib.parse import parse_qs,urlparse
import settings,weather

class ViewerPrecision(unittest.TestCase):
    def test_compass_precision(self):
        options=dict(settings.DEFAULT,lat=12.34567891,lon=-23.45678912)
        saved=settings.clean(options,options['sites'].split(','))
        for key in ('lat','lon'):
            self.assertEqual(saved[key],options[key])
    def test_forecast_privacy(self):
        url=weather.url([10,20],[12.34567891,-23.45678912])
        query=parse_qs(urlparse(url).query)
        self.assertEqual(query['latitude'][0].split(',')[0],'12.35')
        self.assertEqual(query['longitude'][0].split(',')[0],'-23.46')
